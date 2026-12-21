# -*- coding: utf-8 -*-
r"""QQ 机器人服务管理与 Agent 调用。

QQ 协议在 qq_client.py；本模块负责：
    - .cache/config/qq/bot.json 配置（只保存环境变量名，不保存 Secret）；
    - 启动/停止 QQBotClient；
    - 收集本机 Agent 工具（内置工具 + MCP 工具）；
    - 通过本机 /api/agent/chat 运行会话，按显示等级转发回复并接收插话；
    - 维护 QQ 运行/对话日志并通过 SSE qq-log 推给前端。
"""
import base64
import json
import mimetypes
import os
from pathlib import Path
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit
import uuid

import agent_tools
import mcp_client
import qq_client
import webui_agent
import webui_permissions as permissions

from webui_mcp import ensure_mcp_client, load_mcp_servers
from qq_workspaces import QQ_SPACES
from webui_sessions import load_session, remove_session_files, save_qq_turn
from webui_state import cache_layout, HUB, STATE, AGENT_INBOX, AGENT_INBOX_LOCK

QQ_CONFIG_FILE = cache_layout.config("qq_bot.json")
QQ_LOG_LIMIT = 500
SEND_FILE_NAME = "qq_send_file"
SEND_FILE_TOOL = {"type": "function", "function": {
    "name": SEND_FILE_NAME,
    "description": "将当前 QQ 工作区中已有的文件作为附件回复到本轮群聊或私聊。需要先生成文件时，先使用相应工具创建文件。",
    "parameters": {"type": "object", "properties": {
        "path": {"type": "string", "description": "当前 QQ 工作区内的文件路径，可以使用相对路径。"}},
        "required": ["path"], "additionalProperties": False},
}}

QQ_SEND_REPLY_NAME = permissions.REPLY_TOOL
QQ_SEND_REPLY_TOOL = {"type": "function", "function": {
    "name": QQ_SEND_REPLY_NAME,
    "description": "在当前 QQ 会话中主动发送一条文本消息。",
    "parameters": {"type": "object", "properties": {
        "content": {"type": "string", "description": "要发送到 QQ 的文本内容。"}},
        "required": ["content"], "additionalProperties": False},
}}

QQ_MODEL_PAGE = 8
QQ_HISTORY_DEFAULT_COUNT = 50
QQ_HISTORY_DEFAULT_BYTES = 16 * 1024
QQ_COMMANDS = (
    ("/model", "查看并切换本会话模型"),
    ("/model thinking", "查看/设置思考等级"),
    ("/permission", "查看/切换当前工作区的资源权限和操作权限"),
    ("/reply", "回复模式：off/read/at/all [条数]"),
    ("/history", "设置历史条数和内容长度"),
    ("/show", "显示等级：simple/reply/tools/think/all"),
    ("/session", "查看/切换会话"),
    ("/stop", "停止当前回答"),
    ("/help", "查看本帮助"),
)


def _qq_keyboard(buttons, per_row=3):
    """构造 QQ 指令按钮；点击后把 action.data 填进输入框。"""
    rows = []
    row = []
    for index, button in enumerate(buttons):
        label = str(button.get("label") or button.get("command") or "")
        command = str(button.get("command") or "")
        if not command:
            continue
        row.append({
            "id": str(index + 1),
            "render_data": {"label": label[:20], "visited_label": label[:20],
                            "style": 1},
            "action": {"type": 2, "permission": {"type": 2},
                       "data": command, "unsupport_tips": "请升级QQ版本"},
        })
        if len(row) >= per_row:
            rows.append({"buttons": row})
            row = []
    if row:
        rows.append({"buttons": row})
    return {"content": {"rows": rows}} if rows else None


def _qq_help_text():
    return "QQ 机器人指令：\n" + "\n".join(
        f"{name}：{desc}" for name, desc in QQ_COMMANDS)


def _qq_show_config(values):
    """把扁平字段整理成显示等级配置。"""
    mode = values.get("show_mode") or "reply"
    return {
        "mode": mode,
        "simple": mode == "simple",
        "reply": values.get("show_reply") or ("all" if mode != "reply" else "final"),
        "tools": bool(values.get("show_tools")) or mode in ("tools", "think", "all"),
        "tools_error": bool(values.get("show_tools_error")) or mode in ("think", "all"),
        "think": bool(values.get("show_think")) or mode in ("think", "all"),
        "inject": bool(values.get("show_inject")) or mode == "all",
    }

QQ_IMAGE_MAX = 4
QQ_IMAGE_MAX_BYTES = 12 * 1024 * 1024
QQ_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}


def _qq_image_attachments(attachments):
    """从 QQ 消息附件中筛出图片；官方事件把图片放在 attachments。"""
    out = []
    for item in attachments if isinstance(attachments, list) else []:
        if not isinstance(item, dict):
            continue
        url = str(item.get("url") or "").strip()
        if not url or urlsplit(url).scheme.lower() not in ("http", "https"):
            continue
        ctype = str(item.get("content_type") or "").strip().lower()
        filename = str(item.get("filename") or "").lower()
        ext = os.path.splitext(filename)[1]
        if not ctype.startswith("image/") and ext not in QQ_IMAGE_EXTENSIONS:
            continue
        out.append(dict(item, url=url))
        if len(out) >= QQ_IMAGE_MAX:
            break
    return out


def _qq_download_image(attachment):
    url = attachment["url"]
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (compatible; dlqq-qqbot/1.0)",
        "Accept": "image/*,*/*;q=0.8",
    })
    with urllib.request.urlopen(req, timeout=30) as resp:
        content_type = (resp.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        body = resp.read(QQ_IMAGE_MAX_BYTES + 1)
    if len(body) > QQ_IMAGE_MAX_BYTES:
        raise ValueError("图片超过大小限制")
    if not body:
        raise ValueError("图片为空")
    declared = str(attachment.get("content_type") or "").split(";", 1)[0].strip().lower()
    mime = content_type or declared
    if not mime.startswith("image/"):
        mime = mimetypes.guess_type(url)[0] or declared
    if not mime.startswith("image/"):
        raise ValueError("附件不是可识别的图片")
    mime = "image/jpeg" if mime in ("image/jpg", "image/pjpeg") else mime
    return f"data:{mime};base64," + base64.b64encode(body).decode("ascii")


def _qq_message_content(text, images):
    if not images:
        return text
    content = []
    if text:
        content.append({"type": "text", "text": text})
    content.extend({"type": "image_url", "image_url": {"url": url}}
                   for url in images)
    return content


def _qq_model_supports_images(model_name):
    for item in qq_models():
        if item.get("name") == model_name:
            return "image" in (item.get("input_modalities") or ["text"])
    return False


def _qq_scene_values(raw):
    if not isinstance(raw, dict):
        return {}
    scene = raw.get("message_scene")
    ext = scene.get("ext") if isinstance(scene, dict) else None
    values = {}
    for item in ext if isinstance(ext, list) else []:
        if not isinstance(item, str) or "=" not in item:
            continue
        key, value = item.split("=", 1)
        key = key.strip()
        if key:
            values[key] = value.strip()
    return values


def _qq_author_id(author):
    if not isinstance(author, dict):
        return ""
    for key in ("member_openid", "user_openid", "id"):
        value = str(author.get(key) or "").strip()
        if value:
            return value
    return ""


def _qq_author_name(author):
    if not isinstance(author, dict):
        return ""
    for key in ("member_nickname", "nickname", "username"):
        value = str(author.get(key) or "").strip()
        if value:
            return value
    return ""


def _qq_message_elements(raw):
    """提取引用消息的正文、作者和附件；元素允许递归嵌套。"""
    texts = []
    author = {}
    attachments = []

    def walk(items):
        nonlocal author
        for item in items if isinstance(items, list) else []:
            if not isinstance(item, dict):
                continue
            content = item.get("content")
            if isinstance(content, str) and content.strip():
                texts.append(content.strip())
            elif isinstance(content, list):
                for part in content:
                    if (isinstance(part, dict) and part.get("type") == "text"
                            and str(part.get("text") or "").strip()):
                        texts.append(str(part["text"]).strip())
            if not author and isinstance(item.get("author"), dict):
                author = item["author"]
            attachments.extend(item.get("attachments") or [])
            walk(item.get("msg_elements"))

    walk(raw.get("msg_elements") if isinstance(raw, dict) else None)
    return texts, author, attachments


def _qq_stamp():
    """QQ 页面时间戳：与 Agent 的 nowStamp 一致，带毫秒。"""
    now = time.time()
    return (time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now))
            + f".{int(now * 1000) % 1000:03d}")


class QQTurn:
    """将 Agent 的事件流同步到 QQ 页，按同一轮次 ID 更新会话末尾的消息。"""
    def __init__(self, wid, sid, model="", send_text=None, send_file=None):
        self.wid = wid
        self.sid = sid
        self.id = uuid.uuid4().hex
        # 回复凭据不随公开的时间线 ID 广播。每个会话只给自己的运行时投递插话。
        self.reply_key = uuid.uuid4().hex
        self.model = model
        self.send_text = send_text
        self.send_file = send_file
        self.show = _qq_show_config({})
        self.runtime = None
        self.ready = False
        self.pending = {}
        self.initial = None  # Agent 尚未登记时的首批入站消息。
        self.cancelled = threading.Event()
        self.done = threading.Event()
        self.ts = _qq_stamp()
        self.lock = threading.RLock()
        self.seq = 0
        self.ended = False
        self.last_save = 0
        self.steps = []
        self.tools = {}
        self.codex_reasoning = []
        self.context = None
        self.usage = None
        self.session_usage = None

    def publish(self, **change):
        HUB.push("qq-turn", {"workspace_id": self.wid, "session_id": self.sid,
                             "turn_id": self.id, "seq": self.seq, **change})

    def start(self, runtime):
        with self.lock:
            self.runtime = runtime
            self.initial = None
            with AGENT_INBOX_LOCK:
                runtime["qq_turn"] = self
            if self.cancelled.is_set():
                webui_agent._agent_cancel(self.sid, expected=runtime)
            self.publish(started=True)

    def stop(self):
        self.cancelled.set()
        with self.lock:
            if self.runtime:
                webui_agent._agent_cancel(self.sid, expected=self.runtime)

    def _post(self, item):
        return webui_agent._agent_steer(
            self.sid, item["content"], item["ts"], item["id"], expected=self.runtime,
            qq_previews=item.get("qq_previews"))

    def steer(self, content, ts, previews=None):
        """待注入内容由 QQ 页单独展示。和 Agent 页一样，收到 meta 后才写入收件箱。"""
        with self.lock:
            if self.ended or self.cancelled.is_set():
                return False
            item = {"id": uuid.uuid4().hex, "content": content, "ts": ts}
            if previews:
                item["qq_previews"] = previews
            if self.ready and not self._post(item):
                return False
            self.pending[item["id"]] = item
            return True

    def close_request(self):
        with self.lock:
            self.ended = True
            self.runtime = None
            # 请求在 meta 之前失败或被停止时，插话还没交给 Agent 的恢复机制。
            if self.initial:
                self.pending = {self.id: self.initial, **self.pending}
                self.initial = None
            if self.pending and not self.ready:
                previous = webui_agent.load_agent_pending_steering(self.sid)
                saved = {item["id"] for item in previous}
                previous.extend(item for key, item in self.pending.items() if key not in saved)
                webui_agent._save_agent_pending(self.sid, previous)

    def summary(self, text):
        self.record("reasoning", {"text": text + "\n"})

    def add_codex_usage(self, tokens):
        # 一轮可能启动多次 exec。只要有一次缺少统计，就不能给出完整合计。
        with self.lock:
            self.codex_reasoning.append(tokens)

    def record(self, event, data):
        with self.lock:
            if self.ended:
                return
            if event == "meta":
                if self.runtime and not self.ready and not self.cancelled.is_set():
                    for item in self.pending.values():
                        if not self._post(item):
                            return
                    self.ready = True
                return
            if event in ("done", "error"):
                self.finish(event, data)
                return
            stamp = _qq_stamp()
            force = True
            if event in ("token", "reasoning"):
                kind = "answer" if event == "token" else "think"
                text = data.get("text") or ""
                if not text:
                    return
                commentary = event == "token" and bool(data.get("commentary"))
                force = (commentary or not self.steps or self.steps[-1]["type"] != kind
                         or self.steps[-1].get("commentary", False))
                change = {"kind": kind, "delta": text}
                if force:
                    self.steps.append({"type": kind, "chunks": [], "ts": stamp})
                    change["ts"] = stamp
                    if commentary:
                        self.steps[-1]["commentary"] = change["commentary"] = True
                self.steps[-1]["chunks"].append(text)
            elif event == "steer":
                item = {"id": data.get("id") or "", "content": data["content"],
                        "ts": data.get("ts") or stamp}
                self.pending.pop(item["id"], None)
                self.steps.append({"type": "user", **item})
                change = {"steer": item}
            elif event == "inject":
                items = data.get("items") or []
                if not items:
                    return
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    item_id = str(item.get("id") or "")
                    if item.get("kind") == "compaction" and item_id:
                        existing = next(
                            (step for step in self.steps
                             if step.get("type") == "inject"
                             and isinstance(step.get("item"), dict)
                             and step["item"].get("kind") == "compaction"
                             and str(step["item"].get("id") or "") == item_id),
                            None)
                        if existing:
                            existing["item"] = dict(item)
                            continue
                    self.steps.append({"type": "inject", "item": item})
                change = {"items": items}
            elif event == "compaction":
                item_id = str(data.get("id") or "")
                if not item_id:
                    return
                status = str(data.get("status") or "running")
                item = {"kind": "compaction", "id": item_id,
                        "status": status, "mode": data.get("mode") or "summary"}
                existing = next(
                    (step for step in self.steps
                     if step.get("type") == "inject"
                     and isinstance(step.get("item"), dict)
                     and step["item"].get("kind") == "compaction"
                     and str(step["item"].get("id") or "") == item_id),
                    None)
                if status == "none":
                    if existing:
                        self.steps.remove(existing)
                elif existing:
                    existing["item"].update(item)
                else:
                    self.steps.append({"type": "inject", "item": item})
                change = {"compaction": item}
            elif event == "context":
                self.context = dict(data or {})
                change = {"context": self.context}
            elif event in ("tool_pending", "tool", "tool_result"):
                index = data.get("index")
                tool = self.tools.get(index)
                if tool is None:
                    if event == "tool_result":
                        return
                    # 模型每次续跑都可能从 index=0 开始，压缩卡片也可能被移除。
                    # 用首次事件序号标识本轮内的调用，活动索引直接指向步骤。
                    tool = {"type": "tool", "tool_id": str(self.seq + 1),
                            "name": data["name"], "ts": stamp}
                    self.tools[index] = tool
                    self.steps.append(tool)
                elif event == "tool_pending":
                    return
                if event == "tool_result":
                    self.tools.pop(index)
                    failed = bool(data.get("is_error"))
                    tool.update(text=data.get("text"), isError=failed, status="失败" if failed else "完成")
                else:
                    tool.update(name=data["name"], args=data.get("arguments") or {},
                                status="准备中…" if event == "tool_pending" else "调用中")
                change = {"tool": dict(tool)}
            else:
                return
            self.seq += 1
            self.publish(**change)
            if force or time.monotonic() - self.last_save >= 1:
                self.save(self.message())

    def message(self, *, running=False, completed=False, stopped=False, text=""):
        # 磁盘中的草稿按中断处理，只有仍在本进程运行的轮次才显示“运行中”。
        steps = []
        for step in self.steps:
            item = dict(step)
            if "chunks" in item:
                key = "raw" if item["type"] == "answer" else "text"
                item[key] = "".join(item.pop("chunks"))
            if not running and item["type"] == "tool" and "text" not in item:
                item.update(status="已中断", isError=True, text="本轮已中断，未收到工具结果。")
            steps.append(item)
        message = {"role": "assistant", "ts": self.ts, "qq_turn_id": self.id,
                   "content": text or "".join(s["raw"] for s in steps
                                               if s["type"] == "answer" and not s.get("commentary")),
                   "steps": steps, "seq": self.seq}
        if completed and self.codex_reasoning:
            counts = self.codex_reasoning
            message["codex_reasoning"] = {"tokens": sum(counts) if None not in counts else None}
        if self.context is not None:
            message["context"] = self.context
        if self.usage is not None:
            message["usage"] = self.usage
        if self.session_usage is not None:
            message["session_usage"] = self.session_usage
        if running:
            message["running"] = True
        elif not completed:
            message.update(failed="stopped" if stopped else True,
                           label="已停止" if stopped else "已中断")
        return message

    def save(self, message):
        self.last_save = time.monotonic()
        try:
            save_qq_turn(self.sid, message)
        except OSError as exc:
            QQ.log("warn", str(exc))

    def finish(self, event="error", data=None):
        with self.lock:
            if self.ended:
                return
            data = data or {}
            self.ended = True
            self.seq += 1
            stopped = self.cancelled.is_set() or bool(data.get("stopped"))
            if isinstance(data.get("usage"), dict):
                self.usage = data["usage"]
            if isinstance(data.get("session_usage"), dict):
                self.session_usage = data["session_usage"]
            message = self.message(completed=event == "done" and not stopped,
                                   stopped=stopped, text=data.get("text"))
            self.save(message)
            self.publish(ended=True, label=message.get("label") or "已完成",
                         pending_tools=bool(self.tools),
                         codex_reasoning=message.get("codex_reasoning"),
                         context=self.context,
                         usage=self.usage,
                         session_usage=self.session_usage)


def qq_history(sid):
    with AGENT_INBOX_LOCK:
        turn = (AGENT_INBOX.get(sid) or {}).get("qq_turn")
    history = (load_session(sid) or {}).get("history") or []
    if turn and history and history[-1].get("qq_turn_id") == turn.id:
        with turn.lock:
            if turn.ended:
                return (load_session(sid) or {}).get("history") or []
            history[-1] = turn.message(running=True)
    return history

DEFAULT_CONFIG = {
    "app_id_env": "QQ_BOT_APP_ID",
    "app_secret_env": "QQ_BOT_APP_SECRET",
    "model": "",
    "default_model": "",
    "default_thinking": "default",
}


def load_qq_config():
    try:
        with open(QQ_CONFIG_FILE, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError):
        raw = {}
    return normalize_qq_config(raw)


def normalize_qq_config(data):
    data = data if isinstance(data, dict) else {}
    out = dict(DEFAULT_CONFIG)
    out.update({k: data[k] for k in out if k in data})
    out["app_id_env"] = str(out.get("app_id_env") or
                            DEFAULT_CONFIG["app_id_env"]).strip()
    out["app_secret_env"] = str(out.get("app_secret_env") or
                                DEFAULT_CONFIG["app_secret_env"]).strip()
    out["model"] = str(out.get("model") or "").strip()
    out["default_model"] = str(out.get("default_model") or out["model"] or "").strip()
    out["default_thinking"] = (str(out.get("default_thinking") or
                                   "default").strip() or "default")
    return out


def save_qq_config(data):
    raw = data if isinstance(data, dict) else {}
    old = load_qq_config()
    cfg = normalize_qq_config(raw)
    # 凭据表单不携带默认模型时，保留当前默认模型；旧 model 字段仅作兼容。
    if "default_model" not in raw:
        cfg["default_model"] = old.get("default_model") or old.get("model") or ""
    if "default_thinking" not in raw:
        cfg["default_thinking"] = old.get("default_thinking") or "default"
    # 旧配置的模型仅用于补齐历史和初始化；保存凭据不能改动任何会话的选择。
    cfg["model"] = old.get("model") or ""
    os.makedirs(os.path.dirname(QQ_CONFIG_FILE), exist_ok=True)
    tmp = QQ_CONFIG_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, QQ_CONFIG_FILE)
    return cfg


def save_qq_defaults(model, thinking=None):
    """保存新会话默认模型；thinking 省略时沿用已保存的默认思考等级。"""
    models = {m.get("name"): m for m in qq_models()}
    model = str(model or "").strip()
    if model and model not in models:
        raise ValueError("所选新会话默认模型已不可用，请刷新模型列表")
    cfg = load_qq_config()
    if thinking is None:
        thinking = cfg.get("default_thinking") or "default"
    levels = qq_thinking_levels(models[model]) if model else ["default"]
    level = str(thinking or "default").strip()
    if level not in levels:
        level = "default"
    cfg["default_model"] = model
    cfg["default_thinking"] = level
    return save_qq_config(cfg)


class QQService:
    def __init__(self):
        self.bot = None
        self.config = load_qq_config()
        self._lock = threading.RLock()
        self._logs = []
        self._next_id = 1
        self._servers = []
        self._tools = []
        self._local_tools = []
        self._active = 0
        self._stopping = False
        self._model_menus = {}
        self._msg_index = {}
        self._active_requests = {}

    # ---- 日志 ----
    def log(self, level, text, data=None):
        with self._lock:
            item = {
                "id": self._next_id,
                "ts": time.time(),
                "level": str(level or "info"),
                "text": str(text or ""),
                "data": data if isinstance(data, dict) else {},
            }
            self._next_id += 1
            self._logs.append(item)
            if len(self._logs) > QQ_LOG_LIMIT:
                self._logs = self._logs[-QQ_LOG_LIMIT:]
        try:
            HUB.push("qq-log", item)
        except Exception:
            pass

    def logs(self, since=0):
        try:
            since = int(since)
        except (TypeError, ValueError):
            since = 0
        with self._lock:
            return [dict(x) for x in self._logs if x["id"] > since]

    def clear_logs(self):
        with self._lock:
            self._logs = []

    # ---- 状态 ----
    def status(self):
        with self._lock:
            running = bool(self.bot and self.bot.alive())
            return {
                "running": running,
                "app_id_env": self.config.get("app_id_env") or "",
                "app_secret_env": self.config.get("app_secret_env") or "",
                "env_ready": self._env_ready(),
                "tool_count": len(self._tools) + len(self._local_tools) + 1,
                "mcp_tool_count": len(self._tools),
                "local_tool_count": len(self._local_tools) + 1,
                "server_count": len(self._servers),
            }

    def _env_ready(self):
        app_id = str(self.config.get("app_id_env") or "").strip()
        secret = str(self.config.get("app_secret_env") or "").strip()
        return bool(app_id and secret and os.environ.get(app_id) and
                    os.environ.get(secret))

    # ---- 工具 ----
    def refresh_tools(self):
        servers = []
        tools = []
        for srv in load_mcp_servers():
            sid = str(srv.get("id") or "")
            if not sid:
                continue
            try:
                client = ensure_mcp_client(srv)
                raw_tools = client.list_tools()
            except Exception as e:
                self.log("warn", f"MCP {srv.get('name') or sid} 工具加载失败：{e}")
                continue
            for tool in raw_tools:
                if not isinstance(tool, dict):
                    continue
                raw_name = str(tool.get("name") or "").strip()
                if raw_name:
                    # 与 Agent 页的 tools 请求字段一致。对模型公开的名字由 Agent 路由层生成。
                    tools.append(raw_name)
            servers.append(sid)
        tools.sort()
        local_tools = sorted(
            {item["name"] for item in agent_tools.metadata() if item.get("name")}
            | {QQ_SEND_REPLY_NAME})
        with self._lock:
            changed = (servers, tools, local_tools) != (self._servers, self._tools, self._local_tools)
            self._servers = servers
            self._tools = tools
            self._local_tools = local_tools
        if changed:
            self.log("info", f"QQ 工具已加载：MCP {len(tools)} 个，内置 {len(local_tools) + 1} 个")

    # ---- 启动/停止 ----
    def start(self, data=None):
        with self._lock:
            if self.bot and self.bot.alive():
                raise ValueError("QQ 服务已在运行")
            if self._active:
                raise ValueError("上一次 QQ 请求尚未结束")
        cfg = normalize_qq_config(data if data is not None else self.config)
        app_id = os.environ.get(cfg["app_id_env"] or "")
        app_secret = os.environ.get(cfg["app_secret_env"] or "")
        if not app_id or not app_secret:
            raise ValueError(
                "QQ 环境变量未设置：请设置 "
                f"{cfg['app_id_env']} / {cfg['app_secret_env']} 后重启 WebUI")
        prepare_qq_models()
        QQ_SPACES.prepare()
        self.cleanup_deleted_sessions()
        save_qq_config(cfg)
        self.config = cfg
        with self._lock:
            self._stopping = False
            self._msg_index.clear()
        self.refresh_tools()
        try:
            check_api = qq_client.QQApi(app_id, app_secret)
            check_api.token(force=True)
            check_api.gateway()
        except Exception as e:
            raise ValueError(f"QQ 凭据/网关校验失败：{e}") from e
        self.log("info", "正在启动 QQ 服务…")
        bot = qq_client.QQBotClient(
            app_id, app_secret,
            agent_reply=self._agent_reply,
            agent_stop=self.stop_turn,
            log=self.log,
            require_mention=False,
            observe_name=self.observe_name,
        )
        self.bot = bot
        bot.start()
        self.refresh_workspace_names()
        self.log("info", "QQ 服务启动请求已发出")

    def stop(self):
        with self._lock:
            bot, self.bot = self.bot, None
            self._stopping = True
            self._msg_index.clear()
            turns = list(self._active_requests.values())
        for turn in turns:
            turn.stop()
        if bot:
            bot.stop()
            self.log("info", "QQ 服务已停止")

    # ---- Agent ----
    def observe_name(self, kind, target, name, create):
        known, peer = QQ_SPACES.observe_name(kind, target, name, create)
        if peer:
            HUB.push("qq-workspace-name", peer)
        return known

    def refresh_workspace_names(self):
        bot = self.bot
        if bot and bot.alive():
            for peer in QQ_SPACES.snapshot()["workspaces"]:
                bot.refresh_profile(peer["kind"], peer["target"])

    def cleanup_deleted_sessions(self):
        with self._lock:
            for sid in QQ_SPACES.pending_deletes():
                if remove_session_files(sid):
                    QQ_SPACES.finish_delete(sid)
                else:
                    self.log("warn", "QQ 会话已移除，历史文件将在下次启动时重试清理")

    def edit_session(self, wid, sid, action, body):
        with self._lock:
            if action == "model":
                models = {m["name"]: m for m in qq_models()}
                item = models.get(body.get("model"))
                if not item:
                    raise ValueError("所选 Agent 模型已不可用，请刷新模型列表")
                allowed = QQ_SPACES.session_config(wid, sid).get("allowed_models") or []
                if allowed and body.get("model") not in allowed:
                    raise ValueError("此会话未授权使用该模型，请先调整会话可选模型")
                levels = qq_thinking_levels(item)
                _, old_level = QQ_SPACES.session_settings(wid, sid)
                level = body.get("thinking", old_level if old_level in levels else "default")
                if level not in levels:
                    raise ValueError("此模型不支持所选思考等级")
                body = dict(body, thinking=level)
            elif action == "allowed_models":
                models = {m["name"] for m in qq_models()}
                values = body.get("models")
                if not isinstance(values, list):
                    raise ValueError("模型列表格式错误")
                values = list(dict.fromkeys(
                    str(x) for x in values if str(x) in models))
                body = dict(body, models=values)
            if action == "delete":
                with AGENT_INBOX_LOCK:
                    busy = sid in AGENT_INBOX
                if busy or sid in self._active_requests:
                    raise ValueError("该会话仍在生成回答，请在结束后删除")
            QQ_SPACES.edit_session(wid, sid, action, body)
            if action == "delete":
                self._model_menus.pop(sid, None)
                self.cleanup_deleted_sessions()
            self.log("workspace", "QQ 会话已更新", {"workspace_id": wid})

    def move_root(self, path, mode="overwrite", force=False, keep_source=True,
                  keep_failed=True):
        with self._lock:
            sessions = {s["id"] for w in QQ_SPACES.snapshot()["workspaces"]
                        for s in w["sessions"]}
            with AGENT_INBOX_LOCK:
                busy = bool(sessions.intersection(AGENT_INBOX))
            if self._active or busy:
                raise ValueError("请等待当前 QQ 回答结束，再移动根工作区")
            return QQ_SPACES.move_root(path, mode, force, keep_source,
                                       keep_failed)

    def _session_config(self, wid, sid):
        cfg = QQ_SPACES.session_config(wid, sid)
        defaults = {
            "reply_mode": "", "reply_threshold": 1,
            "history_count": QQ_HISTORY_DEFAULT_COUNT,
            "history_bytes": QQ_HISTORY_DEFAULT_BYTES,
            "show_mode": "reply", "show_reply": "final",
            "show_tools": False, "show_tools_error": False,
            "show_think": False, "show_inject": False,
        }
        for key, value in defaults.items():
            if cfg.get(key) is None:
                cfg[key] = value
        if cfg.get("allowed_models") is None:
            cfg["allowed_models"] = []
        return cfg

    def _reply_mode(self, cfg):
        mode = str(cfg.get("reply_mode") or "").lower()
        if mode not in ("off", "read", "at", "all"):
            mode = "all"
        return mode

    def _message_previews(self, items):
        return [{"ts": item.get("ts"), "content": self._format_message(item),
                 "images": len(self._items_images([item]))} for item in items]

    def uninjected(self, wid, sid):
        """只投影当前会话，绝不为查看列表领取插话、下载附件或清空 /history。"""
        if not QQ_SPACES.owns(wid, sid):
            return []
        with self._lock:
            turn = self._active_requests.get(sid)
            if turn is None:
                waiting = QQ_SPACES.qq_messages(wid, sid)
        batches = {}
        recover = True
        if turn:
            if turn.wid != wid:
                return []
            # 与转交插话使用同一把锁，避免把刚转交的一批消息同时计入历史和插话。
            with turn.lock:
                waiting = QQ_SPACES.qq_messages(wid, sid)
                if turn.initial:
                    batches[turn.id] = (turn.initial, "starting")
                state = "recovered" if turn.ended else "steering"
                batches.update((key, (item, state)) for key, item in turn.pending.items())
                # Agent 已写入本轮历史时，不重复显示上轮恢复文件。
                recover = not turn.runtime and not turn.ready
        if recover:
            for item in webui_agent.load_agent_pending_steering(sid):
                batches.setdefault(item["id"], (item, "recovered"))
        items = []
        for item, state in batches.values():
            previews = item.get("qq_previews") or [item]
            items.extend(dict(row, state=state) for row in previews)
        items.extend(dict(row, state="waiting") for row in self._message_previews(waiting))
        return sorted(items, key=lambda item: str(item.get("ts") or ""))

    def _allowed_models(self, cfg):
        models = qq_models()
        allowed = cfg.get("allowed_models") or []
        if allowed:
            models = [m for m in models if m.get("name") in allowed]
        return models

    def _command_reply(self, send_text, text, keyboard=None):
        if send_text:
            try:
                send_text(text, keyboard)
                return ""
            except Exception:
                pass
        return text

    def _command_keyboard(self, buttons):
        return _qq_keyboard(buttons)

    def _help_command(self, send_text):
        text = _qq_help_text() + "\n点击下方按钮会把指令填入聊天框，确认后发送即可。"
        keyboard = self._command_keyboard([
            {"label": name, "command": name} for name, _ in QQ_COMMANDS
        ])
        return self._command_reply(send_text, text, keyboard)

    def _reply_command(self, wid, sid, arg, send_text):
        cfg = self._session_config(wid, sid)
        mode = self._reply_mode(cfg)
        args = arg.split()
        if not args or args[0] == "status":
            text = (f"当前回复模式：{mode}\n"
                    f"阈值：{max(1, int(cfg.get('reply_threshold') or 1))}\n"
                    "/reply off：不接收也不回复普通消息\n"
                    "/reply read：只记录历史，不调用模型\n"
                    "/reply at：仅 @（含 @全体成员）时发送历史+当前消息\n"
                    "/reply all [条数]：达到条数立即发送；@ 立即发送")
            keyboard = self._command_keyboard([
                {"label": "off", "command": "/reply off"},
                {"label": "read", "command": "/reply read"},
                {"label": "at", "command": "/reply at"},
                {"label": "all", "command": "/reply all"},
                {"label": "all 5", "command": "/reply all 5"},
            ])
            return self._command_reply(send_text, text, keyboard)
        mode_new = args[0].lower()
        if mode_new not in ("off", "read", "at", "all"):
            return self._command_reply(send_text, "未知回复模式；可用：off、read、at、all")
        threshold = max(1, int(cfg.get("reply_threshold") or 1))
        if mode_new == "all" and len(args) > 1:
            try:
                threshold = max(1, int(args[1]))
            except (TypeError, ValueError):
                return self._command_reply(send_text, "条数必须是正整数")
        if mode_new == "all":
            QQ_SPACES.clear_qq_messages(wid, sid)
        QQ_SPACES.update_session_config(wid, sid, {
            "reply_mode": mode_new,
            "reply_threshold": threshold if mode_new == "all" else 1,
        })
        suffix = f"（阈值 {threshold}）" if mode_new == "all" else ""
        return self._command_reply(send_text, f"本会话回复模式已设为：{mode_new}{suffix}")

    def _history_command(self, wid, sid, arg, send_text):
        cfg = self._session_config(wid, sid)
        args = arg.split()
        if not args:
            keyboard = self._command_keyboard([
                {"label": "20 条 / 8KB", "command": "/history 20 8192"},
                {"label": "50 条 / 16KB", "command": "/history 50 16384"},
                {"label": "100 条 / 32KB", "command": "/history 100 32768"},
            ])
            return self._command_reply(
                send_text,
                f"当前历史设置：最多 {cfg['history_count']} 条，"
                f"内容最多 {cfg['history_bytes']} Byte。", keyboard)
        if len(args) != 2:
            return self._command_reply(
                send_text, "用法：/history <最大条数> <最大内容长度Byte>；条数最少为 1。")
        try:
            count, size = int(args[0]), int(args[1])
        except (TypeError, ValueError):
            return self._command_reply(send_text, "条数和内容长度必须是正整数")
        if count < 1 or size < 1:
            return self._command_reply(send_text, "条数最少为 1，内容长度必须为正整数")
        QQ_SPACES.update_session_config(wid, sid, {
            "history_count": count, "history_bytes": size})
        return self._command_reply(
            send_text, f"历史设置已保存：最多 {count} 条，内容最多 {size} Byte。")

    def _show_command(self, wid, sid, arg, send_text):
        cfg = self._session_config(wid, sid)
        show = _qq_show_config(cfg)
        args = arg.split()
        if not args or args[0] == "status":
            text = (f"当前显示等级：{show['mode']}\n"
                    f"回答：{show['reply']}；工具：{'开' if show['tools'] else '关'}；"
                    f"工具报错：{'开' if show['tools_error'] else '关'}；"
                    f"思考：{'开' if show['think'] else '关'}；"
                    f"上下文注入：{'开' if show['inject'] else '关'}")
            keyboard = self._command_keyboard([
                {"label": "simple", "command": "/show simple"},
                {"label": "reply final", "command": "/show reply final"},
                {"label": "reply all", "command": "/show reply all"},
                {"label": "tools off", "command": "/show tools noerror"},
                {"label": "tools error", "command": "/show tools error"},
                {"label": "think", "command": "/show think"},
                {"label": "all", "command": "/show all"},
            ])
            return self._command_reply(send_text, text, keyboard)
        kind = args[0].lower()
        values = {
            "show_mode": "reply", "show_reply": "final", "show_tools": False,
            "show_tools_error": False, "show_think": False, "show_inject": False,
        }
        if kind == "simple":
            values = {"show_mode": "simple", "show_reply": "final",
                      "show_tools": False, "show_tools_error": False,
                      "show_think": False, "show_inject": False}
        elif kind == "reply":
            level = (args[1] if len(args) > 1 else "final").lower()
            if level not in ("all", "final"):
                return self._command_reply(send_text, "用法：/show reply <all|final>")
            values.update(show_mode="reply", show_reply=level)
        elif kind == "tools":
            value = (args[1] if len(args) > 1 else "noerror").lower()
            if value in ("error", "true", "on", "yes", "1"):
                show_error = True
            elif value in ("noerror", "false", "off", "no", "0"):
                show_error = False
            else:
                return self._command_reply(send_text, "用法：/show tools <error|noerror>")
            values.update(show_mode="tools", show_reply="all", show_tools=True,
                          show_tools_error=show_error)
        elif kind == "think":
            values.update(show_mode="think", show_reply="all", show_tools=True,
                          show_tools_error=True, show_think=True)
        elif kind == "all":
            values.update(show_mode="all", show_reply="all", show_tools=True,
                          show_tools_error=True, show_think=True, show_inject=True)
        else:
            return self._command_reply(
                send_text, "用法：/show simple|reply <all/final>|tools <error/noerror>|think|all")
        QQ_SPACES.update_session_config(wid, sid, values)
        show = _qq_show_config(values)
        with self._lock:
            turn = self._active_requests.get(sid)
            if turn:
                turn.show.update(show)
        return self._command_reply(
            send_text,
            f"显示等级已设为 {show['mode']}："
            f"回答={show['reply']}，工具={'开' if show['tools'] else '关'}，"
            f"思考={'开' if show['think'] else '关'}，"
            f"上下文={'开' if show['inject'] else '关'}。")

    def _session_command(self, kind, target, command, display_name, send_text):
        wid, sid, answer = QQ_SPACES.route(kind, target, command, display_name)
        if command is None or not command.strip() or command.strip().split()[0] in ("list", "use") \
                or command.strip().split()[0].isdigit():
            peer = next((p for p in QQ_SPACES.snapshot()["workspaces"] if p["id"] == wid), None)
            buttons = []
            if peer:
                for i, session in enumerate((peer.get("sessions") or [])[:12], 1):
                    buttons.append({"label": f"{session.get('number', i)}. {session['title']}",
                                    "command": f"/session {session.get('number', i)}"})
                buttons.append({"label": "新建会话", "command": "/session new"})
            answer = answer or "当前会话列表"
            return self._command_reply(send_text, answer + "\n点击下方按钮切换会话。",
                                       self._command_keyboard(buttons))
        return self._command_reply(send_text, answer or "会话已更新")

    def _model_command(self, wid, sid, choice, send_text=None):
        cfg = self._session_config(wid, sid)
        models = self._allowed_models(cfg)
        current, thinking = QQ_SPACES.session_settings(wid, sid)
        if not models:
            return self._command_reply(
                send_text, "本会话没有可用模型；请调整会话可选模型或在 API/CLI 页检测模型。")
        model_map = {m["name"]: m for m in models}
        command = choice.split(maxsplit=1)
        if command and command[0] == "thinking":
            if current not in model_map:
                return self._command_reply(send_text, "请先使用 /model 选择可用模型")
            levels = qq_thinking_levels(model_map[current])
            if len(levels) == 1:
                return self._command_reply(send_text, "该模型使用默认思考设置，没有可选档位")
            if len(command) == 1 or command[1] not in levels:
                buttons = [{"label": f"思考 {level}", "command": f"/model thinking {level}"}
                           for level in levels]
                return self._command_reply(
                    send_text,
                    f"当前思考等级：{thinking}\n可选：" + "、".join(levels),
                    self._command_keyboard(buttons))
            self.edit_session(wid, sid, "model", {"model": current, "thinking": command[1]})
            return self._command_reply(send_text, f"本会话思考等级：{command[1]}")
        if not choice or choice.split()[0] in ("list", "page"):
            page = 1
            if len(command) > 1:
                try:
                    page = max(1, int(command[1]))
                except (TypeError, ValueError):
                    page = 1
            order = tuple(model_map)
            self._model_menus[sid] = order
            pages = max(1, (len(order) + QQ_MODEL_PAGE - 1) // QQ_MODEL_PAGE)
            page = min(page, pages)
            start = (page - 1) * QQ_MODEL_PAGE
            page_models = order[start:start + QQ_MODEL_PAGE]
            rows = [f"当前模型：{(model_map.get(current) or {}).get('label') or current or '未选择'}"]
            for offset, key in enumerate(page_models):
                number = start + offset + 1
                label = model_map[key].get("label") or key
                rows.append(f"{number}. {label}" + ("（当前）" if key == current else ""))
            rows.append(f"第 {page}/{pages} 页；点击下方按钮把指令填入输入框。")
            buttons = []
            for offset, key in enumerate(page_models):
                number = start + offset + 1
                label = model_map[key].get("label") or key
                buttons.append({"label": f"{number}. {label}", "command": f"/model {number}"})
            if page > 1:
                buttons.append({"label": "上一页", "command": f"/model list {page - 1}"})
            if page < pages:
                buttons.append({"label": "下一页", "command": f"/model list {page + 1}"})
            buttons.append({"label": "思考等级", "command": "/model thinking"})
            return self._command_reply(send_text, "\n".join(rows),
                                       self._command_keyboard(buttons))
        if choice.isascii() and choice.isdigit():
            order = self._model_menus.get(sid, tuple(model_map))
            key = next((k for i, k in enumerate(order, 1) if str(i) == choice), None)
            if key not in model_map:
                return self._command_reply(
                    send_text, "该编号无效或模型已下线，发送 /model 查看最新列表")
        elif choice in model_map:
            key = choice
        else:
            matches = [k for k, m in model_map.items()
                       if choice in (m.get("label"), m.get("model"))]
            if not matches:
                def compact(value):
                    return "".join(c for c in str(value or "").casefold()
                                   if not c.isspace() and c not in "-_")
                query = compact(choice)
                matches = [k for k, m in model_map.items() if query and
                           query in (compact(m.get("label")), compact(m.get("model")))]
            if len(matches) != 1:
                return self._command_reply(
                    send_text, "未找到唯一匹配的模型，请发送 /model 并按编号选择")
            key = matches[0]
        self.edit_session(wid, sid, "model", {"model": key})
        return self._command_reply(
            send_text, "本会话当前模型：" + (model_map[key].get("label") or key))

    def _permission_command(self, wid, sid, arg, send_text):
        parts = arg.lower().split()
        dimensions = {"resource": "resource_mode", "资源": "resource_mode",
                      "operation": "operation_mode", "操作": "operation_mode"}
        labels = {"resource_mode": "资源权限", "operation_mode": "操作权限"}
        category = dimensions.get(parts[0]) if parts else None
        if category and len(parts) == 1:
            key = category.removesuffix("_mode")
            levels = permissions.LEVELS[category]
            buttons = [{"label": label, "command": f"/permission {key} {mode}"}
                       for mode, label in levels.items()]
            lines = [f"{labels[category]} · /permission {key} <等级>"]
            lines.extend(f"{mode}  {label}" for mode, label in levels.items())
            lines.append("提升权限需要在服务器端批准。")
            return self._command_reply(send_text, "\n".join(lines), self._command_keyboard(buttons))

        changes = None
        if category and len(parts) == 2:
            changes = {category: parts[1]}
        elif parts and not category and len(parts) <= 2:
            changes = dict(zip(("resource_mode", "operation_mode"), parts))
        if parts and (not changes or any(v not in permissions.LEVELS[k]
                                         for k, v in changes.items())):
            return self._command_reply(
                send_text, "权限参数无效。发送 /permission resource 或 /permission operation 查看等级。")
        try:
            values = permissions.workspace_permissions(wid, sid, changes)
        except (mcp_client.MCPError, OSError, ValueError) as exc:
            self.log("warn", f"MCP 权限请求失败：{exc}", {"workspace_id": wid, "session_id": sid})
            # MCP 报错可能包含本机路径，QQ 只返回处理结果。
            message = ("服务器拒绝了权限请求。" if "拒绝" in str(exc)
                       else "无法确认 MCP 权限，请检查服务器状态后用 /permission 重新查询。")
            return self._command_reply(send_text, message)
        lines = ["已更新当前工作区权限" if changes else "当前工作区权限"]
        buttons = []
        for key, label in labels.items():
            mode = values[key]
            value = f"{permissions.LEVELS[key][mode]}（{mode}）" if mode else "服务器未返回"
            lines.append(f"{label}：{value}")
            buttons.append({"label": label, "command": "/permission " + key.removesuffix("_mode")})
        lines.extend(["同一工作区的会话共享权限，提权需要在服务器端批准。",
                      "/permission resource <等级>", "/permission operation <等级>"])
        return self._command_reply(send_text, "\n".join(lines), self._command_keyboard(buttons))

    def _handle_command(self, kind, target, wid, sid, text, display_name, send_text):
        parts = text.strip().split(maxsplit=1)
        name = parts[0].lower() if parts else ""
        arg = parts[1] if len(parts) > 1 else ""
        if name in ("/help", "/帮助"):
            return self._help_command(send_text)
        if name == "/session":
            return self._session_command(kind, target, arg, display_name, send_text)
        if name == "/model":
            return self._model_command(wid, sid, arg, send_text)
        if name in qq_client.PERMISSION_COMMANDS:
            return self._permission_command(wid, sid, arg, send_text)
        if name == "/reply":
            return self._reply_command(wid, sid, arg, send_text)
        if name == "/history":
            return self._history_command(wid, sid, arg, send_text)
        if name == "/show":
            return self._show_command(wid, sid, arg, send_text)
        if name in ("/stop", "/停止"):
            return self.stop_turn(kind, target, "")
        if name == "/reply_status":
            return self._reply_command(wid, sid, "", send_text)
        return self._command_reply(
            send_text, f"未知指令：{name}\n\n" + _qq_help_text(),
            self._command_keyboard([
                {"label": name, "command": name} for name, _ in QQ_COMMANDS
            ]))

    def request_turn(self, key, wid, sid):
        with self._lock:
            turn = self._active_requests.get(sid)
            if turn and turn.wid == wid and turn.reply_key == key:
                return turn
        return None

    def file_sender(self, key, wid, sid):
        turn = self.request_turn(key, wid, sid)
        return turn.send_file if turn and not turn.cancelled.is_set() else None

    def text_sender(self, key, wid, sid):
        turn = self.request_turn(key, wid, sid)
        return turn.send_text if turn and not turn.cancelled.is_set() else None

    def simple_sender(self, key, wid, sid):
        try:
            cfg = self._session_config(wid, sid)
        except (OSError, ValueError):
            return False
        return _qq_show_config(cfg)["simple"] and self.text_sender(key, wid, sid) is not None

    def send_qq_reply(self, key, wid, sid, args):
        send = self.text_sender(key, wid, sid)
        if not send:
            return "该 QQ 消息的发送通道已结束", True
        content = args.get("content") if isinstance(args, dict) else ""
        content = str(content or "").strip()
        if not content:
            return "发送内容不能为空", True
        try:
            send(content)
            return "已发送到 QQ", False
        except Exception as exc:
            return f"发送到 QQ 失败：{exc}", True

    def send_workspace_file(self, key, wid, sid, args):
        send = self.file_sender(key, wid, sid)
        if not send:
            return "该 QQ 消息的回复已结束", True
        try:
            raw = args.get("path")
            if not isinstance(raw, str) or not raw.strip():
                raise ValueError("请指定工作区中的文件")
            workspace = QQ_SPACES.workspace(wid)
            if not workspace:
                raise ValueError("此 QQ 工作区已不可用")
            root = Path(workspace["path"])
            candidate = Path(os.path.abspath(root / raw))
            if not candidate.is_relative_to(root):
                raise ValueError("文件必须位于当前 QQ 工作区")
            relative = candidate.relative_to(root)
            if os.name == "nt" and any(":" in p or Path(p).is_reserved() for p in relative.parts):
                raise ValueError("请选择普通工作区文件")
            path = candidate.resolve(strict=True)
            if not path.is_relative_to(root) or not path.is_file():
                raise ValueError("请选择当前 QQ 工作区内的普通文件")
            receipt = send(path)
            return f"已发送文件 {path.name}（消息 ID：{receipt}）", False
        except (OSError, ValueError, RuntimeError, qq_client.QQError) as exc:
            return f"发送文件失败：{exc}", True

    def _remember_message(self, kind, target, sender, text, display_name, raw, sender_name=""):
        scene = _qq_scene_values(raw)
        index = str(scene.get("msg_idx") or (raw.get("id") if isinstance(raw, dict) else "") or "")
        ref_idx = str(scene.get("ref_msg_idx") or "")
        texts, author, quote_attachments = _qq_message_elements(raw)
        if not ref_idx:
            elements = raw.get("msg_elements") if isinstance(raw, dict) else None
            if isinstance(elements, list) and elements and isinstance(elements[0], dict):
                ref_idx = str(elements[0].get("msg_idx") or "")
        cached = {}
        with self._lock:
            if index:
                self._msg_index[(kind, target, index)] = {
                    "sender": sender, "display_name": display_name or "",
                    "sender_name": sender_name or "",
                    "text": text or "",
                }
                if len(self._msg_index) > 2000:
                    for key in list(self._msg_index)[:len(self._msg_index) - 2000]:
                        del self._msg_index[key]
            if ref_idx:
                cached = self._msg_index.get((kind, target, ref_idx)) or {}
        quote = None
        if ref_idx or texts or quote_attachments:
            quote = {
                "sender": (_qq_author_id(author) or cached.get("sender") or ""),
                "display_name": (_qq_author_name(author) or cached.get("display_name") or ""),
                "sender_name": (_qq_author_name(author) or cached.get("sender_name") or ""),
                "text": "\n".join(texts).strip() or cached.get("text") or "",
                "attachments": quote_attachments,
                "ref": ref_idx,
            }
        return quote

    @staticmethod
    def _actor(sender, display_name=""):
        sender = str(sender or "").strip() or "未知"
        display_name = str(display_name or "").strip()
        return f"{sender}（{display_name}）" if display_name else sender

    def _format_message(self, item):
        sender_name = str(item.get("sender_name") or "").strip()
        display_name = str(item.get("display_name") or "").strip()
        who = sender_name or (display_name if item.get("kind") == "c2c" else "") or "QQ用户"
        lines = [f"[QQ用户: {who}]"]
        text = str(item.get("text") or "").strip()
        if text:
            lines.append(text)
        quote = item.get("quote")
        if isinstance(quote, dict) and (
                quote.get("text") or quote.get("attachments") or quote.get("sender")):
            lines.append("[引用消息]")
            if quote.get("text"):
                lines.append(str(quote["text"]).strip())
            elif quote.get("attachments"):
                lines.append("（引用消息包含附件）")
            else:
                lines.append("（引用内容未缓存）")
        if len(lines) == 1:
            lines.append("（图片）")
        return "\n".join(lines)

    def _items_images(self, items):
        out = []
        for item in items:
            attachments = list(item.get("attachments") or [])
            quote = item.get("quote")
            if isinstance(quote, dict):
                attachments.extend(quote.get("attachments") or [])
            for image in _qq_image_attachments(attachments):
                if len(out) >= QQ_IMAGE_MAX:
                    return out
                out.append(image)
        return out

    def stop_turn(self, kind, target, sender=""):
        """只停止这个聊天当前选中的会话，包括正在等待 Agent 就绪的请求。"""
        peer = next((p for p in QQ_SPACES.snapshot()["workspaces"]
                     if p["kind"] == kind and p["target"] == target), None)
        with self._lock:
            turn = self._active_requests.get(peer["current"]) if peer else None
        if not turn:
            return "当前没有正在生成的回答"
        turn.stop()
        self.log("session", "收到 /stop，正在停止本轮回答",
                 {"kind": kind, "target": target, "workspace_id": turn.wid,
                  "session_id": turn.sid, "sender": sender})
        return "正在停止本轮回答…"

    def _content_for_items(self, items, model):
        images = self._items_images(items)
        if images and not model:
            return None, "请发送 /model 或在 QQ 页为本会话选择模型"
        if images and not _qq_model_supports_images(model):
            return None, "当前会话模型不支持图片输入，请发送 /model 选择支持图片的模型"
        if not images and not any(
                str(item.get("text") or "").strip()
                or (isinstance(item.get("quote"), dict) and
                    (item["quote"].get("text") or item["quote"].get("attachments")))
                for item in items):
            return None, "暂不支持这种 QQ 附件"
        image_urls = []
        if images:
            try:
                image_urls = [_qq_download_image(item) for item in images]
            except (OSError, ValueError, urllib.error.URLError) as exc:
                return None, f"读取 QQ 图片失败：{exc}"
        return _qq_message_content(
            "\n\n".join(self._format_message(item) for item in items), image_urls), None

    def _agent_reply(self, kind, target, sender, text, display_name=None, send_file=None,
                     attachments=None, mentioned=True, raw=None, send_text=None,
                     sender_name=None):
        """按接收顺序处理指令和触发条件，耗时的模型轮次交给会话线程。"""
        with self._lock:
            if self._stopping:
                return ""
            self._active += 1
        inbox_changed = False
        try:
            quote = self._remember_message(kind, target, sender, text, display_name, raw,
                                           sender_name or "")
            current = {"kind": kind, "sender": sender, "display_name": display_name or "",
                       "sender_name": sender_name or "", "ts": _qq_stamp(),
                       "text": text, "quote": quote, "attachments": attachments or []}
            with self._lock:
                wid, sid, _ = QQ_SPACES.route(kind, target, None, display_name)
            meta = {"kind": kind, "target": target, "display_name": display_name or "",
                    "sender_name": sender_name or "",
                    "workspace_id": wid, "session_id": sid, "sender": sender}
            stripped = text.strip()
            if stripped.startswith("/"):
                result = self._handle_command(
                    kind, target, wid, sid, stripped, display_name, send_text)
                self.log("session", result or stripped, meta)
                return result
            cfg = self._session_config(wid, sid)
            mode = self._reply_mode(cfg)
            at_event = mentioned and kind in ("group", "channel")
            if mode == "off":
                self.log("chat", text or ("（引用消息）" if quote else "（图片）"),
                         dict(meta, direction="in", ignored=True))
                return ""
            items = QQ_SPACES.append_qq_message(wid, sid, current)
            inbox_changed = True
            trigger = mode == "at" and (kind != "group" or at_event)
            if mode == "all":
                threshold = max(1, int(cfg.get("reply_threshold") or 1))
                trigger = at_event or len(items) >= threshold
            if not trigger:
                self.log("chat", text or ("（引用消息）" if quote else "（图片）"),
                         dict(meta, direction="in", stored=True))
                return ""
            message = "\n\n".join(self._format_message(item) for item in items)
            with self._lock:
                previous = self._active_requests.get(sid)
            content = None
            if previous and not previous.ended and not previous.cancelled.is_set():
                # /model 可以切换下一轮模型，当前轮的图片能力仍按正在运行的模型验证。
                content, error = self._content_for_items(items, previous.model)
                if error:
                    self.log("warn", error, meta)
                    return error
                with previous.lock:
                    accepted = previous.steer(content, current["ts"], self._message_previews(items))
                    if accepted:
                        QQ_SPACES.clear_qq_messages(wid, sid)
                if accepted:
                    self.log("chat", message, dict(meta, direction="in", steering=True))
                    return ""

            model, thinking = QQ_SPACES.session_settings(wid, sid)
            models = self._allowed_models(cfg)
            if model not in {m["name"] for m in models}:
                model = models[0]["name"] if models else ""
                if model:
                    self.edit_session(wid, sid, "model", {"model": model})
                    model, thinking = QQ_SPACES.session_settings(wid, sid)
            if not model:
                return "请发送 /model 或在 QQ 页为本会话选择模型"
            if not previous or content is None or model != previous.model:
                content, error = self._content_for_items(items, model)
                if error:
                    self.log("warn", error, meta)
                    return error
            turn = QQTurn(wid, sid, model, send_text, send_file)
            turn.ts = current["ts"]
            turn.initial = {"id": turn.id, "ts": turn.ts, "content": content,
                            "qq_previews": self._message_previews(items)}
            turn.show = _qq_show_config(cfg)
            worker = threading.Thread(
                target=self._run_turn, args=(turn, previous.done if previous else None,
                                             content, thinking, meta),
                name="qq-turn-" + sid[:8], daemon=True)
            with self._lock:
                if self._stopping:
                    return ""
                self._active_requests[sid] = turn
                self._active += 1
                try:
                    worker.start()
                except Exception:
                    self._active -= 1
                    if previous and not previous.done.is_set():
                        self._active_requests[sid] = previous
                    else:
                        self._active_requests.pop(sid, None)
                    raise
                QQ_SPACES.clear_qq_messages(wid, sid)
            self.log("chat", message, dict(meta, direction="in"))
            return ""
        finally:
            with self._lock:
                self._active -= 1
            if inbox_changed:
                HUB.push("qq-inbox", {"workspace_id": wid, "session_id": sid})

    def _run_turn(self, turn, previous_done, content, thinking, meta):
        try:
            # 只有上轮已停止或在最后一个步骤关闭收件箱时，才需要等待其写回历史。
            if previous_done:
                previous_done.wait()
            if turn.cancelled.is_set():
                return
            self.refresh_tools()
            if turn.cancelled.is_set():
                return
            answer = self._call_agent(turn, content, thinking)
            if answer and not turn.cancelled.is_set():
                self.log("chat", answer, dict(meta, direction="out"))
                self._send_aux(turn.send_text, answer)
        except Exception as exc:
            if not turn.cancelled.is_set():
                self.log("error", f"处理 QQ 消息失败：{exc}", meta)
                self._send_aux(turn.send_text, f"本轮处理失败：{str(exc)[:1000]}")
        finally:
            try:
                turn.close_request()
            finally:
                with self._lock:
                    if self._active_requests.get(turn.sid) is turn:
                        self._active_requests.pop(turn.sid)
                    self._active -= 1
                    turn.done.set()
                # 在 Agent 登记前停止或启动失败也要刷新尚未领取的插话。
                if not turn.ready:
                    HUB.push("qq-inbox", {"workspace_id": turn.wid, "session_id": turn.sid})

    def _send_aux(self, send_text, text):
        if not send_text or not str(text or "").strip():
            return
        try:
            send_text(str(text))
        except Exception as exc:
            self.log("warn", f"发送 QQ 消息失败：{exc}")

    def _tool_message(self, name, args, text=None, is_error=False):
        lines = [f"🔧 工具：{name or '未知'}"]
        if args:
            try:
                rendered = json.dumps(args, ensure_ascii=False)
            except (TypeError, ValueError):
                rendered = str(args)
            lines.append("参数：" + rendered[:1200])
        if text is not None:
            lines.append(("❌ 失败：" if is_error else "✅ 返回：") + str(text)[:2000])
        return "\n".join(lines)

    def _call_agent(self, turn, content, thinking):
        port = int(STATE.get("port") or 0)
        token = str(STATE.get("token") or "")
        if not port or not token:
            raise RuntimeError("WebUI 内部地址未就绪")
        show = turn.show
        codex = turn.model.partition("/")[0] == "cli:codex"
        with self._lock:
            servers = list(self._servers)
            tools = list(self._tools)
            local_tools = list(self._local_tools)
        body = {
            "model": turn.model,
            "workspace_id": turn.wid,
            "session_id": turn.sid,
            "qq_reply_key": turn.reply_key,
            "messages": [{"role": "user", "content": content}],
            "mcp_enabled": bool(servers and tools),
            "servers": servers if tools else [],
            "tools": tools,
            "local_tools": local_tools,
            "thinking": thinking,
        }
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/agent/chat?t={token}",
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        answer_part = ""
        sent_answer = False
        think_part = ""

        def send(text):
            if not turn.cancelled.is_set() and not show["simple"]:
                self._send_aux(turn.send_text, text)

        def flush_think():
            nonlocal think_part
            if show.get("think") and think_part.strip():
                send("🧠 思考\n" + think_part.strip()[:5000])
            think_part = ""

        def finish_step():
            nonlocal answer_part, sent_answer
            flush_think()
            if show["reply"] == "all" and not sent_answer and answer_part.strip():
                send(answer_part.strip())
            answer_part = ""
            sent_answer = False

        try:
            with urllib.request.urlopen(req, timeout=600) as resp:
                event = ""
                for raw_line in resp:
                    line = raw_line.decode("utf-8", "replace").rstrip("\r\n")
                    if line.startswith("event:"):
                        event = line[6:].strip()
                    elif line.startswith("data:"):
                        try:
                            data = json.loads(line[5:].strip())
                        except ValueError:
                            continue
                        if turn.cancelled.is_set():
                            if event in ("done", "error"):
                                return ""
                            continue
                        if event == "token":
                            chunk = str(data.get("text") or "")
                            if data.get("commentary"):
                                flush_think()
                                if show["reply"] == "all":
                                    send(chunk)
                                continue
                            if codex:
                                # Codex 只在 item.completed 时转发整条正文，包括带工具的结构化回答。
                                flush_think()
                                answer_part = chunk
                                sent_answer = show["reply"] == "all" and bool(chunk.strip())
                                if sent_answer:
                                    send(chunk)
                            else:
                                answer_part += chunk
                        elif event == "reasoning":
                            chunk = str(data.get("text") or "")
                            if show.get("think"):
                                think_part += chunk
                        elif event in ("tool_pending", "tool", "steer"):
                            # 工具是否展示不影响回答的分段。插话后也从新的一段开始。
                            finish_step()
                            if event != "tool":
                                continue
                            name = str(data.get("name") or "")
                            args = data.get("arguments") or {}
                            if show.get("tools"):
                                send(self._tool_message(name, args))
                            if name:
                                self.log("tool", f"调用工具：{name}")
                        elif event == "tool_result":
                            name = str(data.get("name") or "")
                            is_error = bool(data.get("is_error"))
                            text_value = str(data.get("text") or "")
                            if name == agent_tools.READ_IMAGE:
                                text_value = text_value.split("\n/session-media/", 1)[0]
                            if name:
                                if is_error:
                                    self.log("warn", f"工具失败：{name} · {text_value[:400]}")
                                else:
                                    self.log("tool", f"工具完成：{name}")
                            if show.get("tools") and (not is_error or show.get("tools_error")):
                                send(self._tool_message(name, {}, text_value, is_error))
                        elif event == "inject" and show.get("inject"):
                            items = data.get("items") or []
                            chunks = []
                            for item in items:
                                if not isinstance(item, dict):
                                    continue
                                title = (item.get("label") or item.get("title")
                                         or item.get("kind") or "上下文")
                                body = (item.get("content") or item.get("text")
                                        or item.get("body") or "")
                                chunks.append(f"📎 {title}\n{str(body)[:3000]}")
                            if chunks:
                                send("\n\n".join(chunks))
                        elif event == "error":
                            raise RuntimeError(
                                str(data.get("error") or "Agent 返回错误"))
                        elif event == "done":
                            if data.get("stopped") or show["simple"]:
                                return ""
                            flush_think()
                            if sent_answer:
                                return ""
                            answer = str(data.get("text") or answer_part).strip()
                            return answer or ("" if show["reply"] == "all" else "（Agent 没有返回内容）")
        except urllib.error.HTTPError as e:
            raw = e.read().decode("utf-8", "replace")
            raise RuntimeError(f"Agent HTTP {e.code}: {raw[:300]}") from e
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise RuntimeError(f"调用本机 Agent 失败：{e}") from e
        raise RuntimeError("本机 Agent 响应中断，未收到结束事件")


QQ = QQService()


def qq_thinking_levels(model):
    info = model.get("thinking") or {}
    if info.get("supported") is False:
        return ["default"]
    values = model.get("reasoning_efforts") or info.get("values")
    return list(dict.fromkeys(["default", *(values or [])]))


def qq_models():
    """给 QQ 页下拉使用的 Agent 可用模型。"""
    try:
        from webui_agent import agent_models
        return agent_models()
    except Exception:
        return []


def prepare_qq_models():
    models = qq_models()
    cfg = load_qq_config()
    legacy = cfg.get("model") or ""
    configured = cfg.get("default_model") or ""
    first = models[0]["name"] if models else ""
    initial = configured if any(m["name"] == configured for m in models) else (
        legacy if any(m["name"] == legacy for m in models) else first)
    thinking = cfg.get("default_thinking") or "default"
    if initial:
        if thinking not in qq_thinking_levels(next(
                m for m in models if m["name"] == initial)):
            thinking = "default"
    else:
        thinking = "default"
    QQ_SPACES.initialise_models(initial, legacy, load_session,
                                initial_thinking=thinking,
                                use_default=bool(initial))
    return models
