# -*- coding: utf-8 -*-
r"""WebUI HTTP Handler。"""
import json
import mimetypes
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs, unquote

from agent.agent_service import AgentService
from agent.webui_agent import (
    _agent_cancel, _agent_steer, _override_int, agent_models, apply_model_overrides,
    augment_ollama_models, detect_openai_apis, find_openai_api, list_chat_configs, list_configs,
    list_corpora, list_models, list_service_configs, load_openai_apis, load_openai_status,
    parse_openai_model, public_openai_api, save_model_override, save_openai_apis, save_openai_status,
)
from chat.chat_service import ChatService
from core import cache_layout, common
from finetuning import webui_finetune
from finetuning.finetune_sources import EXTENSIONS, missing_packages, parse_settings
from llm.llm_models import ApiChatModel, CliChatModel, OllamaChatModel, complete
from providers import cli_client, cli_logs, ollama_client as ollama, openai_client
from qq import qq_service
from qq.qq_workspaces import QQ_SPACES
from rag import ragflow_client
from storage import webui_cache, webui_migration
from storage.webui_dsh import import_dsh_session_archive
from storage.webui_sessions import (
    _agent_session_running, _dsh_media_file, _session_id, _session_public_meta, add_workspace,
    agent_checkpoint_status, apply_generated_title, default_workspace, delete_session,
    delete_workspace, list_sessions, load_session, load_workspace_registry, move_session,
    pick_workspace_folder, rename_session, rename_workspace, resolve_attachment,
    save_attachment, save_session, session_history_page,
)
from tools import agent_tools, mcp_builtin, mcp_client, webui_permissions as permissions
from tools.webui_mcp import (
    _mcp_public_tools, _mcp_signature, _mcp_start_reconnect, _mcp_status_one,
    _normalize_mcp_server, detect_mcp_servers, find_mcp_server, find_mcp_status,
    load_mcp_servers, mcp_status_for, mcp_update_status, save_mcp_servers,
    set_mcp_enabled, start_mcp_client,
)
from training import webui_training
from web.webui_credits import credits
from web.webui_runtime import (
    CHAT_LOCK, CHAT_TIMEOUT, CHAT_WORKER, PROBE_CACHE, VERIFIED, _stop_worker, detect_nvidia, detect_system_chip,
    ensure_worker, latest_versions, port_in_use, probe_python, recommend_torch, remember_verified,
    raw_publisher, spawn, tail_env_log_raw, train_log, verified_info,
)
from web.webui_state import (
    BRIDGE_SCRIPT, CHAT_WORKER_SCRIPT, DSH_IMPORT_MAX_ZIP, DSH_MEDIA_PREFIX, ENV_INSTALL_SCRIPT,
    HUB, LOGO_PATH, LOGO_PNG_PATH, ROOT, SESSION_STORE, SIGN_SCRIPT, STATE, TRAIN_SCRIPT, WEB_DIR,
    ensure_cache_dir,
)


def _app_version_info():
    """读取应用版本，并按版本后缀判断正式版/预览版。"""
    path = os.path.join(ROOT, "code", "config", "version.json")
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {}
    version = str(data.get("version") or "").strip()
    formal = bool(version) and not re.search(
        r"(?:^|[.-])(alpha|beta|rc|preview|dev|snapshot)(?:[.-]|$)",
        version, re.I)
    return {
        "project_name": str(data.get("project_name") or "dlw"),
        "version": version,
        "formal": formal,
        "channel": "正式版" if formal else "预览版",
    }


def _chat_bool(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() not in ("", "0", "false", "off", "no")
    return bool(value)


def _first_user_question(history):
    """提取第一条用户问题；忽略输入区附件追加的 [附件] 行。"""
    for msg in history or []:
        if not isinstance(msg, dict) or msg.get("role") != "user":
            continue
        content = msg.get("content")
        if isinstance(content, list):
            content = " ".join(
                str(part.get("text") or "") for part in content
                if isinstance(part, dict) and part.get("type") == "text")
        lines = [line for line in str(content or "").splitlines()
                 if not line.strip().startswith("[附件]")]
        text = " ".join(" ".join(lines).split())
        if text:
            return text
    return ""


def _title_prompt(question):
    question = " ".join(str(question or "").split())[:2000]
    return (
        "请根据下面这条用户的第一条问题，为这段对话生成一个标题。\n"
        "要求：\n"
        "- 标题概括问题的核心主题；\n"
        "- 标题语言跟随用户的第一条问题，不强制使用中文；\n"
        "- 标题不超过 10 个字符；\n"
        "- 只输出标题本身，不要输出引号、标点、序号或解释。\n\n"
        "用户的第一条问题：\n" + question
    )


def _normalize_generated_title(raw, fallback=""):
    """把模型输出压成单行标题，并严格限制在 10 个字符以内。"""
    text = str(raw or "").strip()
    if not text:
        return str(fallback or "")[:10]
    text = re.sub(r"^```[^\n]*\n?", "", text).strip()
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    text = lines[0] if lines else ""
    text = re.sub(r"^(?:标题|题目|title)\s*[:：]\s*", "", text, flags=re.I)
    text = re.sub(r"^[#>*\-\s]+", "", text)
    text = text.strip("`'\"“”‘’「」『』《》【】[]")
    text = re.sub(r"[。.!！?？:：;；,，]+$", "", text).strip()
    text = re.sub(r"\s+", " ", text)
    if len(text) > 10:
        text = text[:10].rstrip("，。.!！?？:：;；, ")
    if not text:
        return str(fallback or "")[:10]
    return text


def _training_python():
    """预检与启动共用启动时或「环境」页检测的结果，不在表单操作中重复探测设备。"""
    py, reason = common.resolve_python(ROOT)
    if not py:
        raise ValueError(reason)
    known = verified_info(py)
    if not known:
        raise ValueError("请先在「环境」页检测项目 Python")
    info = known["info"]
    missing = [n for n in ("torch", "numpy", "transformers") if not info.get(n)]
    if missing:
        raise ValueError(f"项目 Python 缺少 {' / '.join(missing)}，请先在「环境」页安装训练依赖")
    try:
        version = tuple(int(x) for x in info["version"].split(".")[:2])
    except (KeyError, ValueError):
        version = (0, 0)
    if version < (3, 11):
        raise ValueError("训练需要 Python 3.11 或更高版本，请在「环境」页核对")
    return py


def _training_output(path):
    child = STATE.get("train")
    return bool(child and child.alive()
                and os.path.normcase(os.path.abspath(path)) == STATE.get("train_output"))


def _title_via_local(config_name, prompt, timeout=90):
    """本地字符级模型：起一个一次性 worker，避免污染当前对话状态。"""
    path, _ = common.config_model(ROOT, config_name)
    if not path or _training_output(path):
        return ""
    py, _source = common.resolve_python(ROOT)
    if not py:
        return ""
    inbox = queue.Queue()

    def on_line(line):
        try:
            inbox.put(json.loads(line))
        except ValueError:
            pass

    child = None
    try:
        child = spawn(
            [py, CHAT_WORKER_SCRIPT,
             "--config", config_name, "--parent-pid", str(os.getpid())],
            log_name="chat/title.log", on_line=on_line, stdin_pipe=True)
        deadline = time.time() + timeout
        ready = False
        while time.time() < deadline:
            try:
                msg = inbox.get(timeout=0.5)
            except queue.Empty:
                if not child.alive():
                    return ""
                continue
            event = msg.get("event")
            if event == "error":
                return ""
            if event == "ready":
                ready = True
                break
        if not ready:
            return ""
        if not child.send({"id": "title", "op": "chat", "text": prompt}):
            return ""
        pieces = []
        while time.time() < deadline:
            try:
                msg = inbox.get(timeout=0.5)
            except queue.Empty:
                if not child.alive():
                    return ""
                continue
            event = msg.get("event")
            if event == "error":
                return ""
            if event == "token":
                pieces.append(str(msg.get("text") or ""))
            if event == "done":
                return str(msg.get("text") or "".join(pieces))
        return ""
    except Exception:
        return ""
    finally:
        if child is not None:
            try:
                child.send({"op": "quit"})
            except Exception:
                pass
            try:
                child.stop()
            except Exception:
                pass


def _generate_conversation_title(kind, config_or_model, question):
    selector = str(config_or_model or "").strip()
    if not selector:
        return ""
    try:
        options = {}
        if selector.startswith("api:"):
            api_id, upstream = parse_openai_model(selector)
            api = find_openai_api(api_id) if api_id and upstream else None
            if not api:
                return ""
            openai_client.api_key(api)
            model = ApiChatModel(api=api, model=upstream, timeout=60)
            options["max_tokens"] = 256
        elif selector.startswith("cli:"):
            deadline = time.monotonic() + 45
            model = CliChatModel(model=selector, source="对话标题", poll=lambda: time.monotonic() > deadline)
        else:
            cfg = selector if kind == "agent" else common.config_stem(selector)
            if not ollama.is_remote(cfg):
                if kind == "agent":
                    return ""
                # 本地字符级模型上下文小，用更短的指令减少无关续写。
                short_prompt = (
                    "请为下面的问题生成不超过10个字符的标题，语言跟随问题，只输出标题：\n"
                    + " ".join(str(question or "").split())[:500]
                )
                return _title_via_local(cfg, short_prompt)
            model = OllamaChatModel(model=ollama.model_tag(cfg), timeout=60)
            options["max_tokens"] = 256
        answer = complete(model, [{"role": "user", "content": _title_prompt(question)}], **options)
        return answer.text
    except (OSError, ValueError, RuntimeError, openai_client.OpenAIError):
        return ""


TITLE_LOCK = threading.Lock()
TITLE_RUNNING = set()
TITLE_ATTEMPTED = set()


def _auto_title_job(data, body, old):
    """判断已保存会话是否需要后台生成标题；不在这里调用模型。"""
    if not isinstance(data, dict):
        return None
    if str(data.get("title_source") or "") != "fallback":
        return None
    fallback = str(data.get("title") or "").strip()
    if not fallback or fallback == "新会话":
        return None
    if data.get("dsh_import"):
        return None
    kind = "agent" if data.get("kind") == "agent" else "chat"
    if kind == "agent":
        wid = str(data.get("workspace_id") or "")
        # QQ 会话标题由 qq_workspaces.py 的会话树独立管理，不参与自动标题。
        if wid.startswith("qq-"):
            return None
    question = _first_user_question(data.get("history"))
    if not question and isinstance(old, dict):
        question = _first_user_question(old.get("history"))
    if not question:
        return None
    if kind == "chat":
        selector = str(body.get("config")
                       or (old or {}).get("config")
                       or data.get("config") or "").strip()
    else:
        selector = str(body.get("model")
                       or (old or {}).get("model")
                       or data.get("model") or "").strip()
    if not selector:
        return None
    return {"session_id": data.get("id"), "kind": kind,
            "selector": selector, "question": question,
            "fallback": fallback}


def _run_auto_title(job):
    session_id = job["session_id"]
    try:
        raw = _generate_conversation_title(
            job["kind"], job["selector"], job["question"])
        if not str(raw or "").strip():
            return
        title = _normalize_generated_title(raw, job["fallback"])
        updated = apply_generated_title(
            session_id, job["fallback"], title)
        if not updated:
            return
        HUB.push("session-title", {"session": _session_public_meta(updated)})
    except Exception:
        traceback.print_exc()
    finally:
        with TITLE_LOCK:
            TITLE_RUNNING.discard(session_id)


def _schedule_auto_title(job):
    """异步请求标题；回退标题已保存，不阻塞当前回答。"""
    if not isinstance(job, dict) or not job.get("session_id"):
        return False
    session_id = job["session_id"]
    with TITLE_LOCK:
        if session_id in TITLE_RUNNING or session_id in TITLE_ATTEMPTED:
            return False
        TITLE_RUNNING.add(session_id)
        TITLE_ATTEMPTED.add(session_id)
    threading.Thread(target=_run_auto_title, args=(job,),
                     name="webui-title", daemon=True).start()
    return True


POST_STATE_LOCK = threading.Lock()
ACTIVE_POSTS = set()


class Handler(BaseHTTPRequestHandler):
    server_version = "dlqq-webui/1.0"

    def log_message(self, fmt, *args):        # 静音默认访问日志
        return

    # ---- 工具 ----
    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _err(self, code, msg):
        self._json({"ok": False, "error": msg}, code)

    def _sse_start(self):
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self.end_headers()
        except (BrokenPipeError, ConnectionResetError, OSError):
            if getattr(self, "_sse_ignore_broken", False):
                self._sse_client_gone = True
                return
            raise

    def _sse(self, event, data):
        if getattr(self, "_sse_client_gone", False):
            return
        payload = f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
        try:
            self.wfile.write(payload.encode("utf-8"))
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            # Agent 轮次不能因为浏览器刷新/关闭标签就中止；客户端断开后
            # 继续执行并落盘，等用户下次打开页面读取最终结果。
            if getattr(self, "_sse_ignore_broken", False):
                self._sse_client_gone = True
                return
            raise

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if not n:
            return {}
        try:
            return json.loads(self.rfile.read(n).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return {}

    def _auth(self, qs):
        tok = (qs.get("t") or [""])[0]
        if tok != STATE["token"]:
            self._err(403, "token 无效，请用控制台打印的完整地址打开")
            return False
        return True

    # ---- 静态 ----
    def _static(self, path):
        rel = path.lstrip("/") or "index.html"
        if ".." in rel:
            self._err(400, "bad path")
            return
        if rel == "logo.ico":                      # 旧页面兼容
            fp = LOGO_PATH
        elif rel == "logo.png":                    # 高分辨率站点图标
            fp = LOGO_PNG_PATH
        else:
            fp = os.path.join(WEB_DIR, rel)
        if not os.path.isfile(fp):
            # 模型输出的链接可能是相对路径/本地路径；直接给浏览器 404 会让
            # 用户离开 WebUI。浏览器导航请求返回一个“无法跳转”的提示页，
            # 返回按钮会回到原来的 WebUI（页面会恢复上次的页签和会话）。
            if "text/html" in (self.headers.get("Accept") or "").lower():
                rel_text = (str(rel).replace("&", "&amp;").replace("<", "&lt;")
                            .replace(">", "&gt;").replace('"', "&quot;"))
                body = (
                    "<!doctype html><html lang=\"zh-CN\"><meta charset=\"utf-8\">"
                    "<title>无法打开链接</title>"
                    "<style>body{background:#0f1115;color:#e6e8ee;font:14px/1.6 "
                    "\"Microsoft YaHei\",system-ui;display:flex;min-height:100vh;"
                    "align-items:center;justify-content:center;margin:0}"
                    ".card{max-width:560px;padding:24px 28px;border:1px solid #2a3140;"
                    "border-radius:12px;background:#171a21;box-shadow:0 16px 50px #0006}"
                    "h1{font-size:18px;margin:0 0 10px}p{color:#9aa6b8;word-break:break-all}"
                    "button{margin-top:16px;padding:7px 16px;border:1px solid #3a4b64;"
                    "border-radius:7px;background:#1d2633;color:#dce7f7;cursor:pointer}"
                    "button:hover{background:#263449}</style>"
                    "<div class=\"card\"><h1>无法打开这个链接</h1>"
                    "<p>该地址不是 WebUI 可访问的页面：<b>" + rel_text + "</b></p>"
                    "<p>可以点击下面的按钮回到刚才的页面。</p>"
                    "<button onclick=\"history.length > 1 ? history.back() : "
                    "location.href='/'\">返回</button></div></html>"
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
                return
            self._err(404, f"没有文件：{rel}")
            return
        ext = os.path.splitext(fp)[1].lower()
        ctype = {".html": "text/html; charset=utf-8", ".js": "application/javascript; charset=utf-8",
                 ".css": "text/css; charset=utf-8", ".png": "image/png", ".svg": "image/svg+xml",
                 ".ico": "image/x-icon", ".woff2": "font/woff2", ".woff": "font/woff",
                 ".ttf": "font/ttf", ".otf": "font/otf",
                 ".txt": "text/plain; charset=utf-8"}.get(ext, "application/octet-stream")
        if ext == "" and os.path.basename(fp).lower().startswith("license"):
            ctype = "text/plain; charset=utf-8"
        with open(fp, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        # 页面/脚本更新后避免浏览器拿旧 index.html 或旧 JS
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        self.send_header("Pragma", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    def _session_media(self, path):
        """提供导入会话的图片；路径是 /session-media/<sid>/<safe-name>。

        这里故意不 load_session：图片懒加载会逐个请求，读取几十 MB 的会话 JSON
        只为校验一个文件名不值得；目录和随机会话 ID 已限定在导入媒体侧车。
        """
        rel = path[len(DSH_MEDIA_PREFIX):]
        parts = rel.split("/", 1)
        if len(parts) != 2:
            self._err(404, "media 不存在")
            return
        sid = unquote(parts[0])
        name = unquote(parts[1])
        fp = _dsh_media_file(sid, name)
        if not fp:
            self._err(404, "media 不存在")
            return
        try:
            with open(fp, "rb") as f:
                raw = f.read()
        except OSError:
            self._err(404, "media 不存在")
            return
        ctype = mimetypes.guess_type(fp)[0] or "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "max-age=31536000, immutable")
        self.end_headers()
        try:
            self.wfile.write(raw)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self):
        u = urlparse(self.path)
        qs = parse_qs(u.query, keep_blank_values=True)
        path = u.path
        if path.startswith(DSH_MEDIA_PREFIX):
            self._session_media(path)
            return
        if not path.startswith("/api/"):
            self._static(path)
            return
        if not self._auth(qs):
            return

        if path == "/api/configs":
            kind = (qs.get("kind") or ["train"])[0]
            if kind not in ("train", "finetune"):
                return self._err(400, "配置类型只允许 train 或 finetune")
            self._json({"ok": True, "kind": kind, "configs": list_configs(kind),
                        "defaults": webui_finetune.defaults() if kind == "finetune" else webui_training.defaults()})
        elif path.startswith("/api/finetune/"):
            try:
                self._json({"ok": True, **webui_finetune.read(path.rsplit("/", 1)[1], qs)})
            except (ValueError, OSError) as e:
                self._err(400, str(e))
        elif path == "/api/cache":
            try:
                self._json({"ok": True, **webui_cache.manage()})
            except (OSError, ValueError) as e:
                self._err(400, str(e))
        elif path == "/api/cli":
            self._json({"ok": True, "tools": cli_client.status(refresh=True)})
        elif path == "/api/cli/logs":
            try:
                cursor = int(qs.get("cursor", ["0"])[0])
            except ValueError:
                return self._err(400, "日志游标无效")
            self._json({"ok": True, **cli_logs.snapshot(qs.get("call", [""])[0],
                                                       qs.get("previous", [""])[0], cursor)})
        elif path == "/api/sessions":
            reg = load_workspace_registry()
            sid = (qs.get("id") or [""])[0]
            if sid:
                data = load_session(sid)
                if not data:
                    return self._err(404, "会话不存在")
                interrupted = None
                if (data.get("kind") or "") == "agent":
                    interrupted = agent_checkpoint_status(sid, data)
                # 完整模型历史只给后端续聊用，不回传浏览器；导入会话可能很大。
                data = dict(data)
                data.pop("model_history", None)
                data.pop("chat_checkpoint", None)
                # 工具声明快照只给后端复用缓存前缀，不把完整 schema 回传浏览器。
                data.pop("tool_snapshot", None)
                data["running"] = _agent_session_running(sid)
                data["interrupted"] = interrupted
                extra = {}
                if (qs.get("history_page") or [""])[0]:
                    page = session_history_page(
                        data,
                        (qs.get("history_before") or [None])[0],
                        (qs.get("history_limit") or ["24"])[0],
                        (qs.get("history_turns") or [None])[0])
                    data = dict(data)
                    data["history"] = page.pop("history")
                    extra = page
                return self._json({"ok": True, "workspaces": reg.get("workspaces") or [],
                                   "workspace": default_workspace(reg),
                                   "session": data, **extra})
            kind = (qs.get("kind") or [""])[0] or None
            workspace = (qs.get("workspace") or [""])[0] or None
            self._json({"ok": True, "workspaces": reg.get("workspaces") or [],
                        "workspace": default_workspace(reg),
                        "last_agent_workspace": reg.get("last_agent_workspace") or "",
                        "last_agent_session": reg.get("last_agent_session") or {},
                        "last_chat_session": reg.get("last_chat_session") or "",
                        "sessions": list_sessions(kind, workspace)})
        elif path == "/api/workspaces":
            reg = load_workspace_registry()
            self._json({"ok": True, "workspaces": reg.get("workspaces") or [],
                        "default": default_workspace(reg),
                        "last_agent_workspace": reg.get("last_agent_workspace") or ""})
        elif path == "/api/models":
            self._json({"ok": True, "models": list_models()})
        elif path == "/api/version":
            self._json({"ok": True, **_app_version_info()})
        elif path == "/api/licenses":
            try:
                data = credits(ROOT, qs.get("component", ["webui"])[0])
            except ValueError as exc:
                return self._err(400, str(exc))
            self._json({"ok": True, **data})
        elif path == "/api/chat/configs":
            self._json({"ok": True, "configs": list_chat_configs()})
        elif path == "/api/service/configs":
            self._json({"ok": True, "configs": list_service_configs()})
        elif path == "/api/corpora":
            self._json({"ok": True, "corpora": list_corpora()})
        elif path == "/api/train/status":
            self._json({"ok": True, **webui_training.status()})
        elif path == "/api/train/log":
            self._json({"ok": True, **train_log(STATE.get("train_log", ""))})
        elif path == "/api/server/status":
            c = STATE["server"]
            self._json({"ok": True, "running": bool(c and c.alive()),
                        "port": STATE.get("server_port")})
        elif path == "/api/env":
            check = (qs.get("check") or ["0"])[0] not in ("", "0", "false")
            py, source = common.resolve_python(ROOT)
            c = STATE.get("env_install")
            installing = bool(c and c.alive())
            if not py:
                return self._json({"ok": False, "python": "", "source": source,
                                   "error": source, "info": None, "missing": [],
                                   "installing": installing})
            known = verified_info(py)
            info = known["info"] if known else None
            if check:
                info = probe_python(py, use_cache=False)
                if info.get("ok"):
                    remember_verified(py, info)
            missing = [n for n in ("torch", "numpy", "transformers")
                       if not (info or {}).get(n)]
            gpu = detect_nvidia()
            chip = detect_system_chip(gpu)
            recommend = recommend_torch(gpu, info)
            # RAGFlow 只在 WebUI 启动探测或 RAG 页手动探测；环境页的
            # 「检测环境」不重复访问外部 RAGFlow 服务，这里只回读最近状态。
            ragflow_status = STATE.get("ragflow_status") or {
                "ok": False, "status": "unknown", "reachable": False,
                "dataset_count": 0, "datasets": [], "error": "",
            }
            return self._json({
                "ok": bool(info and info.get("ok") and not missing),
                "python": py,
                "source": source,
                "verified": bool(info and info.get("ok")),
                "info": info,
                "missing": missing,
                "installing": installing,
                "finetune_missing": missing_packages(EXTENSIONS),
                "webui_python": sys.executable,
                "system": {"gpu": gpu, "chip": chip,
                           "devices": (info or {}).get("devices") or [],
                           "ragflow": ragflow_status,
                           "torch_recommend": recommend},
            })
        elif path == "/api/env/log":
            c = STATE.get("env_install")
            self._json({
                "ok": True,
                "raw": tail_env_log_raw(),
                "running": bool(c and c.alive()),
            })
        elif path == "/api/env/latest":
            py, _ = common.resolve_python(ROOT)
            known = verified_info(py) if py else None
            info = known["info"] if known else None
            if py and not info:
                info = probe_python(py, use_cache=True)
            gpu = detect_nvidia()
            latest = latest_versions(info, gpu)
            self._json(latest)
        elif path == "/api/mcp/configs":
            servers = load_mcp_servers()
            self._json({"ok": True, "servers": servers,
                        "defaults": mcp_builtin.form_defaults(),
                        "status": mcp_status_for(servers)})
        elif path == "/api/rag/config":
            try:
                cfg = ragflow_client.load_config()
            except ragflow_client.RAGFlowError as e:
                return self._err(400, str(e))
            self._json({"ok": True, "config": ragflow_client.public_config(cfg)})
        elif path == "/api/rag/probe":
            status = ragflow_client.probe(timeout=4)
            STATE["ragflow_status"] = status
            self._json({"ok": True, "ragflow": status})
        elif path == "/api/rag/models":
            # RAG 页的“大模型检索”只列 API / CLI 对话模型，本地字符级模型
            # 不适合做检索词改写；这里不返回任何 Key。
            models = []
            for item in list_chat_configs():
                if item.get("backend") not in ("openai", "cli"):
                    continue
                models.append({
                    "name": item.get("name") or "",
                    "label": item.get("label") or item.get("name") or "",
                    "model": item.get("model") or "",
                    "backend": item.get("backend") or "",
                    "api_id": item.get("api_id") or "",
                    "tool_use": item.get("tool_use") or "unknown",
                })
            self._json({"ok": True, "models": models})
        elif path == "/api/rag/logs":
            limit = (qs.get("limit") or ["50"])[0]
            self._json({"ok": True,
                        "logs": ragflow_client.load_traces(limit)})
        elif path == "/api/openai/configs":
            self._json({"ok": True,
                        "apis": [public_openai_api(a) for a in load_openai_apis()],
                        "status": load_openai_status()})
        elif path == "/api/mcp/permissions":
            self._workspace_permissions((qs.get("workspace_id") or [""])[0],
                                        (qs.get("session_id") or [""])[0])
        elif path == "/api/agent/configs":
            servers = load_mcp_servers()
            self._json({"ok": True, "models": agent_models(),
                        "servers": [s for s in servers if mcp_client.is_enabled(s)],
                        "disabled_servers": [s["id"] for s in servers if not mcp_client.is_enabled(s)],
                        "local_tools": agent_tools.metadata(),
                        "status": mcp_status_for(servers)})
        elif path == "/api/qq/config":
            qq_service.QQ.refresh_workspace_names()
            self._json({
                "ok": True,
                "config": qq_service.load_qq_config(),
                "status": qq_service.QQ.status(),
                "models": qq_service.prepare_qq_models(),
                **QQ_SPACES.snapshot(),
            })
        elif path == "/api/qq/workspaces":
            self._json({"ok": True, **QQ_SPACES.snapshot()})
        elif path == "/api/qq/history":
            wid = (qs.get("workspace") or [""])[0]
            sid = (qs.get("session") or [""])[0]
            if not QQ_SPACES.owns(wid, sid):
                return self._err(404, "此 QQ 工作区没有该会话")
            if (qs.get("pending_only") or [""])[0] == "1":
                return self._json({"ok": True, "uninjected": qq_service.QQ.uninjected(wid, sid)})
            history = qq_service.qq_history(sid)
            if (qs.get("history_page") or [""])[0]:
                page = session_history_page(
                    {"history": history},
                    (qs.get("history_before") or [None])[0],
                    (qs.get("history_limit") or ["24"])[0],
                    (qs.get("history_turns") or [None])[0])
                self._json({"ok": True, **page})
            else:
                self._json({"ok": True, "history": history})
        elif path == "/api/qq/logs":
            since = (qs.get("since") or ["0"])[0]
            self._json({"ok": True, "status": qq_service.QQ.status(),
                        "logs": qq_service.QQ.logs(since)})
        elif path == "/api/agent/tools":
            sid = (qs.get("server") or [""])[0]
            server = find_mcp_server(sid)
            if not server:
                return self._err(404, "MCP 服务器不存在")
            if not mcp_client.is_enabled(server):
                return self._err(409, "MCP 服务器已禁用")
            status = find_mcp_status(sid)
            if not status.get("tools"):
                status = _mcp_status_one(server)
                mcp_update_status(sid, **status)
            server_name = str(server.get("name") or sid or "")
            public_tools = []
            for tool in status.get("tools") or []:
                if not isinstance(tool, dict):
                    continue
                raw_name = str(tool.get("name") or "")
                public_tools.append({
                    "name": raw_name,
                    "public_name": mcp_client.public_tool_name(
                        server_name, raw_name),
                    "description": tool.get("description") or "",
                    **{key: tool[key] for key in ("dlqq_tool", "tool_label") if key in tool},
                })
            self._json({"ok": bool(status.get("ok")),
                        "tools": public_tools,
                        "error": status.get("error") or ""})
        elif path == "/api/events":
            self._events()
        else:
            self._err(404, f"未知接口：{path}")

    def _import_dsh(self, qs):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except (TypeError, ValueError):
            length = 0
        if length <= 0:
            return self._err(400, "ZIP 数据为空")
        if length > DSH_IMPORT_MAX_ZIP:
            return self._err(400, "ZIP 超过 320MB，拒绝导入")
        try:
            raw = self.rfile.read(length)
            workspace_id = (qs.get("workspace_id") or [""])[0]
            name = (qs.get("name") or [""])[0]
            result = import_dsh_session_archive(
                raw, workspace_id=workspace_id, source_name=name)
            reg = load_workspace_registry()
            self._json({"ok": True, **result,
                        "sessions": list_sessions(),
                        "workspaces": reg.get("workspaces") or []})
        except ValueError as e:
            self._err(400, str(e))
        except Exception as e:
            self._err(500, f"{type(e).__name__}: {e}")

    def do_POST(self):
        u = urlparse(self.path)
        qs = parse_qs(u.query)
        path = u.path
        if not self._auth(qs):
            return
        exclusive = path == "/api/migrate/run"
        with POST_STATE_LOCK:
            if webui_migration.MIGRATING.is_set() or STATE.get("migration_restart"):
                return self._err(409, "正在迁移数据，请稍后再操作")
            if exclusive:
                if ACTIVE_POSTS:
                    return self._err(409, "还有请求正在处理，请等待对话或写入结束再迁移")
                webui_migration.MIGRATING.set()
            ACTIVE_POSTS.add(self)
        try:
            self._dispatch_post(path, qs)
        finally:
            with POST_STATE_LOCK:
                ACTIVE_POSTS.discard(self)
                if exclusive:
                    webui_migration.MIGRATING.clear()

    def _dispatch_post(self, path, qs):
        if path == "/api/sessions/import-dsh":
            self._import_dsh(qs)
            return
        body = self._body()

        try:
            if path == "/api/cache":
                if not webui_migration.MIGRATION_LOCK.acquire(blocking=False):
                    return self._err(409, "数据迁移期间无法修改缓存")
                try:
                    report = webui_cache.manage(body)
                except (OSError, ValueError) as e:
                    return self._err(400, str(e))
                finally:
                    webui_migration.MIGRATION_LOCK.release()
                self._json({"ok": True, **report})
            elif path in ("/api/config/save", "/api/env/install", "/api/env/stop",
                          "/api/train/start", "/api/train/stop",
                          "/api/finetune/start", "/api/finetune/stop"):
                try:
                    with webui_cache.LOCK:
                        if path == "/api/config/save":
                            self._config_save(body)
                        elif path == "/api/env/install":
                            self._env_install(body)
                        elif path == "/api/env/stop":
                            self._env_stop()
                        elif path == "/api/train/start":
                            self._train_start(body)
                        elif path == "/api/train/stop":
                            self._json({"ok": True, **webui_training.stop()})
                        elif path == "/api/finetune/start":
                            self._json({"ok": True, **webui_finetune.start(body)})
                        else:
                            self._json({"ok": True, **webui_finetune.stop()})
                except (ValueError, OSError) as e:
                    self._err(400, str(e))
                except RuntimeError as e:
                    self._err(409, str(e))
            elif path in ("/api/train/check", "/api/finetune/check"):
                try:
                    if path == "/api/train/check":
                        plan = webui_training.check(body.get("updates"))
                        try:
                            _training_python()
                        except ValueError as exc:
                            plan["environment_error"] = str(exc)
                    else:
                        plan = webui_finetune.check(body)
                    self._json({"ok": True, **plan})
                except (ValueError, OSError) as e:
                    self._err(400, str(e))
            elif path in ("/api/train/pick", "/api/finetune/pick"):
                try:
                    purpose = "corpus" if path == "/api/train/pick" else str(body.get("purpose") or "")
                    picked = pick_workspace_folder(purpose=purpose)
                    self._json({"ok": True, "path": picked or ""})
                except (ValueError, OSError, subprocess.TimeoutExpired) as e:
                    self._err(400, str(e))
            elif path == "/api/chat":
                self._chat(body)
            elif path == "/api/server/start":
                self._server_start(body)
            elif path == "/api/server/stop":
                self._stop("server")
            elif path == "/api/mcp/permissions":
                if not isinstance(body, dict):
                    return self._err(400, "权限请求必须是 JSON 对象")
                changes = {k: v for k, v in body.items()
                           if k not in ("workspace_id", "session_id")}
                self._workspace_permissions(body.get("workspace_id"), body.get("session_id"), changes)
            elif path == "/api/mcp/configs":
                try:
                    servers = save_mcp_servers(body.get("servers"))
                except ValueError as e:
                    return self._err(400, str(e))
                self._json({"ok": True, "servers": servers})
            elif path == "/api/mcp/enabled":
                try:
                    server = set_mcp_enabled(body.get("id"), body.get("enabled"))
                except ValueError as e:
                    return self._err(400, str(e))
                self._json({"ok": True, "server": server})
            elif path == "/api/rag/config":
                try:
                    cfg = ragflow_client.save_config(body)
                except ragflow_client.RAGFlowError as e:
                    return self._err(400, str(e))
                self._json({"ok": True,
                            "config": ragflow_client.public_config(cfg)})
            elif path == "/api/rag/test":
                self._rag_test(body)
            elif path == "/api/rag/retrieve":
                self._rag_retrieve(body)
            elif path == "/api/rag/llm_retrieve":
                self._rag_llm_retrieve(body)
            elif path == "/api/rag/logs/clear":
                ragflow_client.clear_traces()
                self._json({"ok": True})
            elif path == "/api/mcp/test":
                self._mcp_test(body)
            elif path == "/api/mcp/detect":
                status = detect_mcp_servers()
                self._json({"ok": True, "status": status})
            elif path == "/api/mcp/restart":
                self._mcp_restart(body)
            elif path == "/api/openai/configs":
                try:
                    apis = save_openai_apis(body.get("apis") or [])
                except ValueError as e:
                    return self._err(400, str(e))
                status = detect_openai_apis()
                self._json({"ok": True,
                            "apis": [public_openai_api(a) for a in apis],
                            "status": status})
            elif path == "/api/openai/detect":
                status = detect_openai_apis()
                self._json({"ok": True, "status": status})
            elif path == "/api/openai/test":
                self._openai_test(body)
            elif path == "/api/openai/model":
                self._openai_model_save(body)
            elif path == "/api/cli/model":
                override = body.get("override")
                if not isinstance(override, dict):
                    return self._err(400, "缺少 CLI 模型设置")
                try:
                    for key in ("context", "output"):
                        if key in override:
                            override[key] = _override_int(override[key])
                    providers = cli_client.save_model(body.get("model"), override)
                except (ValueError, TypeError, OverflowError) as exc:
                    return self._err(400, str(exc))
                except OSError as exc:
                    return self._err(500, str(exc))
                self._json({"ok": True, "tools": providers})
            elif path == "/api/sessions":
                sid = _session_id(body.get("id"))
                old = load_session(sid) if sid else None
                data = save_session(body)
                if not data:
                    return self._err(400, "会话数据不合法")
                job = _auto_title_job(data, body, old)
                self._json({"ok": True, "session": _session_public_meta(data),
                            "sessions": list_sessions(),
                            "workspaces": load_workspace_registry().get("workspaces") or []})
                if job:
                    _schedule_auto_title(job)
            elif path == "/api/sessions/delete":
                confirm_workspace = body.get("confirm_workspace")
                confirm_name = body.get("confirm_name")
                if confirm_workspace is None or confirm_name is None:
                    return self._err(
                        400, "删除会话需要输入工作区名称和会话名称确认")
                ok = delete_session(
                    body.get("id") or "",
                    confirm_workspace=confirm_workspace,
                    confirm_name=confirm_name)
                if not ok:
                    return self._err(
                        400, "删除失败：工作区名称或会话名称不正确，或会话不存在")
                self._json({"ok": ok, "sessions": list_sessions()})
            elif path == "/api/sessions/rename":
                data = rename_session(body.get("id") or "", body.get("title") or "")
                if not data:
                    return self._err(404, "会话不存在")
                self._json({"ok": True, "session": _session_public_meta(data)})
            elif path == "/api/sessions/move":
                data = move_session(body.get("id") or "", body.get("workspace_id") or "")
                if not data:
                    return self._err(400, "会话或工作区不存在，且只有 Agent 会话可以移动")
                self._json({"ok": True, "session": _session_public_meta(data),
                            "sessions": list_sessions()})
            elif path == "/api/attachments":
                # 输入区粘贴/选择的 .txt/.md 先缓存，前端再把返回的绝对路径追加到消息里。
                try:
                    info = save_attachment(body.get("session_id"),
                                           body.get("name"),
                                           body.get("content"))
                except ValueError as e:
                    return self._err(400, str(e))
                self._json({"ok": True, **info})
            elif path == "/api/attachments/check":
                # 会话首次保存和移动后，草稿可能仍引用旧附件路径。
                raw_paths = body.get("paths")
                if not isinstance(raw_paths, list):
                    raw_paths = []
                items = []
                for raw_path in raw_paths[:100]:
                    value = str(raw_path or "").strip()
                    if not value:
                        continue
                    real = resolve_attachment(value)
                    items.append({"path": value, "resolved": real, "ok": bool(real)})
                self._json({"ok": True, "items": items})
            elif path == "/api/workspaces/pick":
                try:
                    initial = QQ_SPACES.snapshot()["root"] if body.get("scope") == "qq" else ""
                    picked = pick_workspace_folder(initial)
                except Exception as e:
                    return self._err(500, f"{type(e).__name__}: {e}")
                self._json({"ok": True, "path": picked or ""})
            elif path == "/api/workspaces":
                action = str(body.get("action") or "add").lower()
                if action == "rename":
                    wid = str(body.get("id") or "")
                    default_ws = default_workspace()
                    if default_ws and wid == default_ws.get("id"):
                        return self._err(400, "默认工作区不允许改名")
                    w = rename_workspace(wid, body.get("title") or "")
                    if not w:
                        return self._err(404, "工作区不存在")
                    reg = load_workspace_registry()
                    return self._json({"ok": True, "workspace": w,
                                       "workspaces": reg.get("workspaces") or []})
                if action == "delete":
                    confirm_name = body.get("confirm_name")
                    confirm_path = body.get("confirm_path")
                    if confirm_name is None or confirm_path is None:
                        return self._err(
                            400, "删除工作区需要输入工作区名称和路径确认")
                    ok = delete_workspace(
                        body.get("id") or "",
                        confirm_name=confirm_name,
                        confirm_path=confirm_path)
                    if not ok:
                        return self._err(
                            400, "删除失败：默认工作区不能删除，或工作区名称/路径不正确")
                    reg = load_workspace_registry()
                    return self._json({"ok": True,
                                       "workspaces": reg.get("workspaces") or [],
                                       "default": default_workspace(reg),
                                       "sessions": list_sessions()})
                try:
                    w = add_workspace(body.get("path") or "", body.get("title") or "")
                except ValueError as e:
                    return self._err(400, str(e))
                reg = load_workspace_registry()
                self._json({"ok": True, "workspace": w,
                            "workspaces": reg.get("workspaces") or []})
            elif path == "/api/agent/inbox":
                sid = _session_id(body.get("session_id") or body.get("id"))
                if not sid:
                    return self._err(400, "缺少会话 ID")
                content = body.get("content")
                if isinstance(content, list):
                    content = [p for p in content if isinstance(p, dict)]
                elif not isinstance(content, str):
                    content = ""
                content = SESSION_STORE.resolve_paths(sid, content)
                accepted = _agent_steer(sid, content, body.get("ts") or "",
                                        body.get("request_id") or "")
                self._json({"ok": True, "accepted": bool(accepted),
                            "id": (accepted or {}).get("id") or "",
                            "placement": "steering" if accepted else "queue"})
            elif path == "/api/agent/stop":
                sid = _session_id(body.get("session_id") or body.get("id"))
                if not sid:
                    return self._err(400, "缺少会话 ID")
                result = _agent_cancel(sid)
                self._json({"ok": True,
                            "stopped": bool(result.get("stopped")),
                            "pending_steering": result.get("pending_steering") or []})
            elif path == "/api/agent/chat":
                self._agent_chat(body)
            elif path == "/api/qq/config":
                try:
                    cfg = qq_service.save_qq_config(body)
                except (OSError, ValueError) as e:
                    return self._err(400, f"{type(e).__name__}: {e}")
                self._json({"ok": True, "config": cfg,
                            "status": qq_service.QQ.status()})
            elif path == "/api/qq/default-model":
                try:
                    cfg = qq_service.save_qq_defaults(body.get("model"),
                                                      body.get("thinking"))
                except (OSError, ValueError) as e:
                    return self._err(400, f"{type(e).__name__}: {e}")
                self._json({"ok": True, "config": cfg,
                            "models": qq_service.prepare_qq_models(),
                            "status": qq_service.QQ.status()})
            elif path == "/api/qq/root":
                try:
                    keep_source = body.get("keep_source", True)
                    if isinstance(keep_source, str):
                        keep_source = keep_source.strip().lower() not in (
                            "0", "false", "off", "no", "")
                    keep_failed = body.get("keep_failed", True)
                    if isinstance(keep_failed, str):
                        keep_failed = keep_failed.strip().lower() not in (
                            "0", "false", "off", "no", "")
                    move_info = qq_service.QQ.move_root(
                        body.get("path"),
                        body.get("mode") or "overwrite",
                        body.get("force"),
                        bool(keep_source),
                        bool(keep_failed))
                except (OSError, ValueError) as e:
                    return self._err(400, str(e))
                self._json({"ok": True, "move": move_info,
                            **QQ_SPACES.snapshot()})
            elif path == "/api/qq/workspace/name":
                try:
                    QQ_SPACES.rename(body.get("workspace_id"), body.get("name"))
                except ValueError as exc:
                    return self._err(400, str(exc))
                self._json({"ok": True})
            elif path in ("/api/qq/session/rename", "/api/qq/session/delete",
                          "/api/qq/session/model", "/api/qq/session/allowed-models"):
                try:
                    qq_service.QQ.edit_session(str(body.get("workspace_id") or ""),
                                               str(body.get("session_id") or ""),
                                               path.rsplit("/", 1)[1].replace("-", "_"), body)
                except (ValueError, OSError) as exc:
                    return self._err(400, str(exc))
                self._json({"ok": True})
            elif path == "/api/qq/session":
                wid = str(body.get("workspace_id") or "")
                peer = next((w for w in QQ_SPACES.snapshot()["workspaces"] if w["id"] == wid), None)
                if not peer:
                    return self._err(404, "QQ 工作区不存在")
                _, sid, reply = QQ_SPACES.route(peer["kind"], peer["target"], str(body.get("command") or ""))
                qq_service.QQ.log("session", reply, {"workspace_id": wid, "session_id": sid})
                self._json({"ok": True, "reply": reply, **QQ_SPACES.snapshot()})
            elif path == "/api/qq/start":
                try:
                    qq_service.QQ.start(body.get("config") or body)
                except (ValueError, OSError) as e:
                    return self._err(400, str(e))
                self._json({"ok": True, "status": qq_service.QQ.status()})
            elif path == "/api/qq/stop":
                qq_service.QQ.stop()
                self._json({"ok": True, "status": qq_service.QQ.status()})
            elif path == "/api/qq/logs/clear":
                qq_service.QQ.clear_logs()
                self._json({"ok": True})
            elif path in ("/api/migrate/scan", "/api/migrate/preview"):
                try:
                    if path.endswith("/scan"):
                        data = webui_migration.scan_migration(body.get("path"))
                    else:
                        data = webui_migration.preview_migration(body.get("path"), body.get("options"))
                except (ValueError, OSError) as e:
                    return self._err(400, str(e))
                self._json({"ok": True, **data})
            elif path == "/api/migrate/run":
                try:
                    data = webui_migration.run_migration(
                        body.get("path"), body.get("options"),
                        body.get("revision"), body.get("confirm"))
                except (ValueError, OSError) as e:
                    return self._err(400, str(e))
                STATE["migration_restart"] = True
                try:
                    self._json({"ok": True, "restarting": True, **data})
                finally:
                    # 客户端断开也必须重新加载已迁入的配置和工作区。
                    from web.webui_main import schedule_restart
                    schedule_restart()
            elif path == "/api/sign":
                self._sign(body)
            else:
                self._err(404, f"未知接口：{path}")
        except Exception as e:
            traceback.print_exc()
            self._err(500, f"{type(e).__name__}: {e}")

    # ---- 业务处理 ----
    def _workspace_permissions(self, wid, sid, changes=None):
        try:
            values = permissions.workspace_permissions(wid, sid, changes)
        except ValueError as exc:
            return self._err(400, str(exc))
        except (OSError, mcp_client.MCPError) as exc:
            return self._err(502, str(exc))
        self._json({"ok": True, "levels": permissions.LEVELS, **values})

    def _config_save(self, body):
        name = str(body.get("name") or "")
        kind = body.get("kind", "train")
        updates = body.get("updates")
        if not isinstance(updates, dict) or not updates or any(
                not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]*", key)
                or not isinstance(value, (str, float, int))
                or any(ch in str(value) for ch in ("\r", "\n", "\0"))
                for key, value in updates.items()):
            return self._err(400, "配置键或参数值不合法，每个参数只能占一行")
        p = common.config_path(ROOT, name, kind)
        if name != os.path.basename(p) or os.path.islink(p):
            return self._err(400, "配置名不合法")
        create = body.get("create") is True
        if not create and not os.path.isfile(p):
            return self._err(404, f"没有这个配置：{name}")
        values = {} if create else common.load_properties(p)
        if "expected" in body and body["expected"] != values:
            return self._err(409, "配置文件已更改，请重新载入或另存为新配置")
        if kind == "finetune":
            parse_settings({**values, **updates})
        elif create:
            webui_training.settings(updates, form=True)
        elif "expected" in body:
            # 原始配置页可能包含旧版遗留键，保留这些键，和训练入口一样忽略它们。
            webui_training.settings({**values, **updates})
        if create:
            label = "本地微调" if kind == "finetune" else "从零训练"
            os.makedirs(os.path.dirname(p), exist_ok=True)
            try:
                with open(p, "x", encoding="utf-8") as f:
                    f.write(f"# {label}配置\n")
                    for key, value in updates.items():
                        f.write(f"{key}={value}\n")
            except FileExistsError:
                return self._err(409, f"{label}配置已存在，请换一个名称")
            return self._json({"ok": True, "changed": [], "added": list(updates)})
        backup = cache_layout.path("config/backups/" + kind)
        ensure_cache_dir()
        os.makedirs(backup, exist_ok=True)
        shutil.copy2(p, os.path.join(backup, f"{name}.{time.time_ns()}.bak"))
        changed, added = common.save_properties(p, updates)
        self._json({"ok": True, "changed": changed, "added": added})

    def _env_stop(self):
        """停止正在运行的依赖安装；必须连同 pip 子进程一起结束。"""
        c = STATE.get("env_install")
        if not c or not c.alive():
            STATE["env_install"] = None
            return self._json({"ok": True, "stopped": False})
        c.stop(tree=True)
        STATE["env_install"] = None
        HUB.push("env-raw", {"data": "\r\n[环境] 安装已停止\r\n"})
        self._json({"ok": True, "stopped": True})

    def _env_install(self, body):
        """用项目内置 Python 安装训练 / 对话依赖。"""
        c = STATE.get("env_install")
        if c and c.alive():
            return self._err(409, "环境依赖正在安装，请等待完成")
        if any(webui_finetune.running(key) for key in ("train", "finetune", "server")):
            return self._err(409, "训练、微调或桥接服务正在运行，请先停止再安装依赖")
        with CHAT_LOCK:
            _stop_worker()                # 避免 pip 覆盖正在使用的 torch DLL
        py, source = common.resolve_python(ROOT)
        if not py:
            return self._err(400, source)
        if body.get("finetune_only") is True:
            if not missing_packages(EXTENSIONS):
                return self._json({"ok": True, "skipped": True, "message": "微调扩展已安装"})
            args = [py, ENV_INSTALL_SCRIPT, "--finetune-only"]
            return self._spawn_install(args, body)
        raw_index = body.get("torch_index")
        index = "auto" if raw_index is None else str(raw_index).strip()
        torch_type = (body.get("torch_type") or "").strip().lower()
        category = (body.get("torch_category") or "").strip().lower()
        spec = (body.get("torch_version") or "").strip()
        torch_version = spec
        suffix = ""
        if spec:
            m = re.fullmatch(
                r"([0-9][0-9A-Za-z.!_-]*)(?:\+(cpu|cu\d+|xpu|rocm[0-9.]+))?",
                spec)
            if not m:
                return self._err(400, "torch_version 不合法，示例：2.14.1 或 2.14.1+cu126")
            torch_version = m.group(1)
            suffix = m.group(2) or ""
        if suffix:
            index = suffix
        elif torch_type in ("cpu", "xpu"):
            index = torch_type
        elif torch_type == "gpu" and not re.fullmatch(r"cu\d+", index):
            index = recommend_torch(detect_nvidia())["index"]
        if not (index in ("auto", "cpu", "xpu")
                or re.fullmatch(r"cu\d+", index or "")
                or re.fullmatch(r"rocm[0-9.]+", index or "")
                or (category == "apple" and not index)
                or index.startswith(("https://", "http://"))):
            return self._err(400, "torch_index 不合法")
        if index == "auto":
            index = recommend_torch(detect_nvidia())["index"]
        if not index and category != "apple":
            return self._err(400, "未找到可用的 PyTorch 版本")
        numpy_version = (body.get("numpy_version") or "").strip()
        transformers_version = (body.get("transformers_version") or "").strip()
        for label, value in (("numpy_version", numpy_version),
                             ("transformers_version", transformers_version)):
            if value and not re.fullmatch(r"[0-9][0-9A-Za-z.!_-]*", value):
                return self._err(400, f"{label} 不合法，示例：2.5.4")

        known = verified_info(py)
        info = known["info"] if known else probe_python(py, use_cache=True)
        installed_torch = (info.get("torch_version") or "").strip()
        installed_base = installed_torch.split("+", 1)[0]
        m = re.search(r"\+(cpu|cu\d+|xpu|rocm[0-9.]+)", installed_torch)
        installed_channel = m.group(1) if m else ""
        torch_match = (index == installed_channel) if installed_channel else (index == "cpu")
        skip_torch = bool(info.get("torch")) and (
            (not torch_version or torch_version == installed_base) and torch_match)
        skip_numpy = bool(info.get("numpy")) and (
            not numpy_version or numpy_version == (info.get("numpy_version") or ""))
        skip_transformers = bool(info.get("transformers")) and (
            not transformers_version or
            transformers_version == (info.get("transformers_version") or ""))
        if skip_torch and skip_numpy and skip_transformers:
            return self._json({"ok": True, "skipped": True,
                               "message": "已安装，无需重复安装"})

        args = [py, ENV_INSTALL_SCRIPT,
                "--torch-index", index]
        if skip_torch:
            args.append("--skip-torch")
        if skip_numpy:
            args.append("--skip-numpy")
        if skip_transformers:
            args.append("--skip-transformers")
        if torch_version and not skip_torch:
            args += ["--torch-version", torch_version]
        if numpy_version and not skip_numpy:
            args += ["--numpy-version", numpy_version]
        if transformers_version and not skip_transformers:
            args += ["--transformers-version", transformers_version]
        self._spawn_install(args, body)

    def _spawn_install(self, args, body):
        if body.get("no_cache"):
            args.append("--no-cache-dir")
        name = f"env/install-{time.strftime('%Y%m%d-%H%M%S')}.log"
        PROBE_CACHE.clear()
        VERIFIED.clear()
        STATE["env_install"] = spawn(
            args, name, raw=True,
            on_raw=lambda data: HUB.push("env-raw", {"data": data}))
        self._json({"ok": True, "log": name})

    def _train_start(self, body):
        cfg = str(body.get("config") or "")
        if not cfg.endswith(".properties"):
            return self._err(400, "请选择一个 .properties 配置")
        p = common.config_path(ROOT, cfg)
        if cfg != os.path.basename(p) or os.path.islink(p):
            return self._err(400, "配置名不合法")
        if webui_finetune.running("finetune") or webui_finetune.running("env_install"):
            return self._err(409, "微调或环境安装正在运行，请先停止")
        if not os.path.isfile(p):
            return self._err(404, f"没有这个配置：{cfg}")
        c = STATE["train"]
        if c and c.alive():
            return self._err(409, "已有训练在跑")
        name = os.path.splitext(os.path.basename(p))[0]
        py = _training_python()
        log_name = f"train/{name}-{time.strftime('%Y%m%d-%H%M%S')}-{time.time_ns() % 1000000000:09d}.log"
        args = [py, TRAIN_SCRIPT,
                "--config", os.path.relpath(p, ROOT), "--parent-pid", str(os.getpid())]
        if type(body.get("resume", False)) is not bool:
            return self._err(400, "resume 只能为布尔值")
        args.append("resume=true" if body.get("resume") else "resume=false")
        saved = webui_training.settings(common.load_properties(p))
        if "updates" in body and webui_training.settings(body["updates"], form=True) != saved:
            return self._err(409, "训练配置已更改，请重新载入并核对后再启动")
        output = os.path.normcase(os.path.abspath(common.resolve_path(ROOT, saved["out_path"])))
        with CHAT_LOCK:
            # 另一个启动请求可能已在本次等待对话进程释放期间进入。
            if STATE.get("train") and STATE["train"].alive():
                return self._err(409, "已有训练在跑")
            # 释放目标模型的常驻推理进程，避免占用显存或在重训后继续返回旧权重的结果。
            if CHAT_WORKER["key"] and CHAT_WORKER["key"][0] == output:
                _stop_worker()
            child = spawn(args, log_name, raw=True, on_raw=raw_publisher(HUB.push, "train-raw", log_name))
            STATE.update(train=child, train_config=cfg, train_output=output, train_stopped=False,
                         train_log=log_name, train_max_iters=saved["max_iters"], train_resume=bool(body.get("resume")))
        self._json({"ok": True, **webui_training.status()})

    def _stop(self, which):
        c = STATE.get(which)
        if c and c.alive():
            c.stop()
        STATE[which] = None
        self._json({"ok": True})

    def _chat(self, body):
        config = str(body.get("config") or "").strip()
        cfg = common.config_stem(config)
        web_search = _chat_bool(body.get("web_search"))
        remote = config.startswith(("api:", "cli:")) or (cfg and ollama.is_remote(cfg))
        if web_search and (not remote or config.startswith("cli:")):
            return self._err(400, "联网工具只支持可调用工具的 API 或 Ollama 模型")
        if remote:
            if not isinstance(body.get("messages"), list) or not body["messages"]:
                return self._err(400, "消息为空")
            try:
                body = SESSION_STORE.resolve_paths(_session_id(body.get("session_id")), body)
                service = ChatService(config if config.startswith(("api:", "cli:")) else cfg,
                                      body, web_search, self._sse)
            except (ValueError, RuntimeError, OSError, openai_client.OpenAIError) as exc:
                return self._err(400, str(exc))
            self._sse_start()
            try:
                service.run()
            except (BrokenPipeError, ConnectionResetError):
                return
            except Exception as exc:
                self._sse("error", {"error": f"{type(exc).__name__}: {exc}"})
            return

        # 本地进程只接收文本，历史由本次请求提供，不在子进程里跨会话缓存。
        history = body.get("history", [])
        if not isinstance(history, list):
            return self._err(400, "history 必须为消息列表")
        history = [{"role": item["role"], "content": item["content"]} for item in history[-16:]
                   if isinstance(item, dict) and item.get("role") in ("user", "assistant")
                   and isinstance(item.get("content"), str) and not item.get("failed")]
        text = str(body.get("text") or "").strip()
        if not text:
            return self._err(400, "消息为空")
        if not cfg or "/" in cfg or "\\" in cfg or cfg.startswith("."):
            return self._err(400, "配置名不合法")
        path, _props = common.config_model(ROOT, cfg)
        if not path:
            return self._err(404, f"配置 {cfg} 对应的权重不存在（检查 model=）")
        output = os.path.normcase(os.path.abspath(path))

        py, src = common.resolve_python(ROOT)
        if not py:
            return self._err(400, src)
        known = verified_info(py)
        if not known:
            return self._err(400, "项目 Python 还没检测过；请先在「环境」页点“检测环境”")
        if not known["info"].get("torch") or not known["info"].get("transformers"):
            return self._err(400, "项目 Python 缺少 torch / transformers；请先在「环境」页安装训练依赖")
        with CHAT_LOCK:
            if _training_output(output):
                return self._err(409, f"{os.path.basename(path)} 正在训练，换一个模型对话")
            try:
                w = ensure_worker((output, cfg, tuple(sorted(_props.items()))), py, cfg)
            except RuntimeError as e:
                return self._err(502, str(e))
            rid = f"{int(time.time() * 1000)}-{threading.get_ident()}"
            if not w["child"].send({"id": rid, "op": "chat", "text": text, "history": history}):
                _stop_worker()
                return self._err(502, "对话进程已退出，请重试")
            self._sse_start()
            deadline = time.time() + CHAT_TIMEOUT
            try:
                while True:
                    if time.time() > deadline:
                        self._sse("error", {"error": "生成超时"})
                        break
                    try:
                        msg = w["queue"].get(timeout=1.0)
                    except queue.Empty:
                        if not w["child"].alive():
                            _stop_worker()
                            self._sse("error", {"error": "对话进程已退出"})
                            break
                        continue
                    if msg.get("id") != rid:
                        continue
                    ev = msg.get("event")
                    if ev == "meta":
                        self._sse("meta", {"model": os.path.basename(path), "config": cfg,
                                           "info": msg.get("info") or {}})
                    elif ev in ("token", "reasoning"):
                        self._sse(ev, {"text": msg.get("text") or ""})
                    elif ev == "done":
                        self._sse("done", {"text": msg.get("text") or ""})
                        break
                    elif ev == "error":
                        self._sse("error", {"error": msg.get("error") or "未知错误"})
                        break
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass

    def _server_start(self, body):
        c = STATE["server"]
        if c and c.alive():
            return self._err(409, "服务已在运行")
        port = int(body.get("port") or 49128)
        if port_in_use(port):
            return self._err(409, f"端口 {port} 已被占用（可能有上次残留的服务进程），"
                                  "请先结束它，或换一个端口")
        raw_targets = [str(n).strip() for n in (body.get("configs") or [])
                       if isinstance(n, str) and str(n).strip()]
        cfgs = [common.config_stem(n) for n in raw_targets
                if not n.startswith("api:") and not n.startswith("cli:")]
        api_ids = [n[4:].split("/", 1)[0] for n in raw_targets
                   if n.startswith("api:")]
        cli_targets = [n for n in raw_targets if n.startswith("cli:")]
        targets = raw_targets or [c["name"] for c in common.chat_configs(ROOT)]
        local_targets = [common.config_stem(n) for n in targets
                         if (not n.startswith("api:")
                             and not n.startswith("cli:")
                             and not ollama.is_remote(n))]
        if not local_targets and not api_ids and not cli_targets:
            # “全部配置”时 API 配置由 http_server 默认全部加载；CLI 同理。
            api_ids = []
        probe = local_targets[0] if local_targets else ""
        if not probe:
            all_cfgs = common.chat_configs(ROOT)
            probe = all_cfgs[0]["name"] if all_cfgs else ""
        if not local_targets and not api_ids and not cli_targets and raw_targets:
            return self._err(400, "没有可用配置，无法启动桥接服务")
        py, source = common.resolve_python(ROOT)
        if not py:
            return self._err(400, source)
        known = verified_info(py)
        if not known:
            info = probe_python(py, use_cache=False)
            if not info.get("ok"):
                return self._err(400, info.get("error") or "项目 Python 检测失败")
            remember_verified(py, info)
            known = {"info": info}
        if not known["info"].get("torch") or not known["info"].get("transformers"):
            return self._err(400, "项目 Python 缺少 torch / transformers；请先在「环境」页安装训练依赖")
        args = [py, BRIDGE_SCRIPT,
                "--port", str(port), "--events", "--parent-pid", str(os.getpid()),
                "--ollama-url", ollama.base_url()]
        for name in local_targets:
            args += ["--config", name]
        for api_id in api_ids:
            args += ["--openai-api", api_id]
        for name in cli_targets:
            args += ["--cli-model", name]

        def on_line(line):
            if line.startswith("@@EV@@ "):
                try:
                    ev = json.loads(line[7:])
                    if isinstance(ev, dict) and ev.get("t") == "embedding":
                        HUB.push("server-embedding", ev)
                    else:
                        HUB.push("server-chat", ev)
                except ValueError:
                    pass
            HUB.push("server-log", {"line": line})

        STATE["server"] = spawn(args, f"server/{port}.log", on_line=on_line)
        STATE["server_port"] = port
        self._json({"ok": True, "port": port})

    def _mcp_test(self, body):
        try:
            cfg = _normalize_mcp_server(body.get("server") or {})
            saved = find_mcp_server(cfg["id"])
            if not mcp_client.is_enabled(cfg) or (saved and not mcp_client.is_enabled(saved)):
                return self._err(409, "请先启用 MCP 服务器")
            persistent = bool(saved and _mcp_signature(saved) == _mcp_signature(cfg))
            if persistent:
                client = start_mcp_client(saved)
                tools = client.list_tools()
            else:
                client = mcp_client.client_for(cfg)
                try:
                    tools = client.list_tools()
                finally:
                    client.close()
        except Exception as e:
            return self._err(502, f"MCP 连接失败：{type(e).__name__}: {e}")
        public_tools = _mcp_public_tools(cfg, tools, client)
        # 测试未保存的地址或传输只预览工具，不覆盖正在使用的目录和来源标记。
        if persistent:
            mcp_update_status(cfg["id"], ok=True, state="connected",
                              tools=public_tools, error="")
        self._json({"ok": True, "server": cfg["name"], "tools": public_tools,
                    "persistent": persistent})

    def _mcp_restart(self, body):
        sid = str(body.get("id") or "").strip()
        server = find_mcp_server(sid)
        if not server:
            return self._err(404, "MCP 服务器不存在")
        if not mcp_client.is_enabled(server):
            return self._err(409, "请先启用 MCP 服务器")
        try:
            client = start_mcp_client(server, force=True)
            tools = client.list_tools()
        except Exception as e:
            mcp_update_status(sid, ok=False, state="reconnecting",
                              attempts=0,
                              last_error=f"{type(e).__name__}: {e}",
                              error=f"{type(e).__name__}: {e}")
            _mcp_start_reconnect(sid, server)
            return self._err(502, f"MCP 重连失败：{type(e).__name__}: {e}")
        public_tools = _mcp_public_tools(server, tools, client)
        mcp_update_status(sid, ok=True, state="connected", attempts=0,
                          last_error="", error="", tools=public_tools)
        self._json({"ok": True, "state": "connected", "tools": public_tools})

    def _openai_test(self, body):
        try:
            cfg = openai_client.normalize_api(body.get("api") or {})
        except ValueError as e:
            return self._err(400, str(e))
        try:
            models = openai_client.list_model_infos(cfg)
            models = augment_ollama_models(cfg, models)
            detected = [dict(m) for m in models]
            models = apply_model_overrides(cfg, models)
        except Exception as e:
            return self._err(502, f"API 连接失败：{type(e).__name__}: {e}")
        saved = find_openai_api(cfg.get("id") or "")
        if saved:
            status = load_openai_status()
            status[cfg["id"]] = {"ok": True, "models": models,
                                 "detected": detected, "error": ""}
            save_openai_status(status)
        self._json({"ok": True, "name": cfg["name"], "models": models,
                    "saved": bool(saved)})

    def _rag_config_from_body(self, body):
        """测试/检索时允许使用表单里的草稿配置；空 API Key 沿用已保存值。"""
        data = body.get("config") if isinstance(body.get("config"), dict) else body
        existing = ragflow_client.load_config()
        return ragflow_client.normalize_config(data, existing)

    def _rag_test(self, body):
        try:
            cfg = self._rag_config_from_body(body)
        except ragflow_client.RAGFlowError as e:
            return self._err(400, str(e))
        try:
            datasets = ragflow_client.list_datasets(cfg)
        except ragflow_client.RAGFlowError as e:
            public = ragflow_client.public_config(cfg)
            STATE["ragflow_status"] = {
                "ok": False, "status": "error", "reachable": False,
                "dataset_count": 0, "datasets": [], "error": str(e),
                "base_url": public.get("base_url"),
                "port": public.get("port"),
                "api_key_env": public.get("api_key_env"),
                "env_ready": bool(public.get("env_ready")),
            }
            return self._err(502, str(e))
        public = ragflow_client.public_config(cfg)
        STATE["ragflow_status"] = {
            "ok": True, "status": "ok", "reachable": True,
            "dataset_count": len(datasets), "datasets": [
                {"id": str(item.get("id") or ""),
                 "name": str(item.get("name") or item.get("id") or "")}
                for item in datasets
                if isinstance(item, dict) and item.get("id")
            ], "error": "",
            "base_url": public.get("base_url"),
            "port": public.get("port"),
            "api_key_env": public.get("api_key_env"),
            "env_ready": bool(public.get("env_ready")),
        }
        STATE["ragflow_status"]["dataset_count"] = len(
            STATE["ragflow_status"]["datasets"])
        self._json({"ok": True, "datasets": datasets, "count": len(datasets),
                    "config": public})

    def _rag_retrieve(self, body):
        question = str(body.get("question") or "").strip()
        if not question:
            return self._err(400, "检索问题不能为空")
        try:
            cfg = self._rag_config_from_body(body)
        except ragflow_client.RAGFlowError as e:
            return self._err(400, str(e))
        dataset_ids = body.get("dataset_ids")
        if not isinstance(dataset_ids, list) or not dataset_ids:
            dataset_ids = cfg.get("dataset_ids") or []
        if not dataset_ids:
            return self._err(400, "请至少选择一个知识库")
        try:
            chunks = ragflow_client.retrieve(
                cfg, question, dataset_ids, body.get("top_k"))
        except ragflow_client.RAGFlowError as e:
            return self._err(502, str(e))
        self._json({"ok": True, "chunks": chunks, "count": len(chunks),
                    "config": ragflow_client.public_config(cfg)})

    def _rag_llm_retrieve(self, body):
        question = str(body.get("question") or "").strip()
        if not question:
            return self._err(400, "检索问题不能为空")
        try:
            cfg = self._rag_config_from_body(body)
        except ragflow_client.RAGFlowError as e:
            return self._err(400, str(e))
        dataset_ids = body.get("dataset_ids")
        if not isinstance(dataset_ids, list) or not dataset_ids:
            dataset_ids = cfg.get("dataset_ids") or []
        if not dataset_ids:
            return self._err(400, "请至少选择一个知识库")
        model = str(body.get("model") or "").strip() or None
        try:
            result = agent_tools.llm_retrieve(
                question, dataset_ids=dataset_ids,
                top_k=body.get("top_k"), model=model, cfg=cfg,
                source="rag")
        except ValueError as e:
            return self._err(400, str(e))
        except ragflow_client.RAGFlowError as e:
            return self._err(502, str(e))
        except openai_client.OpenAIError as e:
            return self._err(502, f"大模型检索失败：{e}")
        except (RuntimeError, OSError, urllib.error.URLError) as e:
            return self._err(502, f"大模型检索失败：{type(e).__name__}: {e}")
        self._json({
            "ok": True,
            **result,
            "original_question": question,
            "config": ragflow_client.public_config(cfg),
        })

    def _openai_model_save(self, body):
        api_id = str(body.get("api_id") or "").strip()
        model_name = str(body.get("model") or "").strip()
        if not api_id or not model_name:
            return self._err(400, "缺少 api_id 或 model")
        api = find_openai_api(api_id)
        if not api:
            return self._err(404, "API 配置不存在")
        raw = body.get("override")
        if not isinstance(raw, dict):
            raw = {}
        ov = {}
        for key in ("context", "output"):
            if key in raw:
                if raw.get(key) in (None, ""):
                    continue
                n = _override_int(raw.get(key))
                if not n:
                    return self._err(400, f"{key} 必须是正整数")
                ov[key] = n
        if "output_field" in raw:
            field = raw["output_field"]
            if not isinstance(field, str) or not field.strip():
                return self._err(400, "请填写最大输出的请求字段名")
            field = field.strip()
            if field in ("model", "messages", "stream", "stream_options", "tools", "tool_choice",
                         "temperature", "top_p", "thinking", "reasoning_effort", "response_format"):
                return self._err(400, f"{field} 已用于其他请求参数")
            ov["output_field"] = field
        if raw.get("tool_use") in ("native", "none", "unknown"):
            ov["tool_use"] = raw["tool_use"]
        modalities = raw.get("input_modalities")
        if isinstance(modalities, list):
            vals = [str(x) for x in modalities if str(x) in ("text", "image")]
            if vals:
                ov["input_modalities"] = list(dict.fromkeys(vals))
        efforts = raw.get("reasoning_efforts")
        if isinstance(efforts, dict):
            clean = {}
            for level, value in efforts.items():
                level = str(level or "").strip()
                if not level or level == "default" or level in clean:
                    return self._err(400, "思考档位名称不能为空、重复或使用保留名称 default")
                clean[level] = None if level == "off" else (str(value or "").strip() or None)
            if clean:
                ov["reasoning_efforts"] = clean
        elif "reasoning_efforts" in raw and efforts is None:
            ov["reasoning_efforts"] = None

        try:
            per_api = save_model_override(api_id, model_name, ov)
        except OSError as exc:
            return self._err(500, str(exc))

        status = load_openai_status()
        entry = status.get(api_id) or {}
        base = entry.get("detected") or entry.get("models") or []
        models = apply_model_overrides({**api, "model_overrides": per_api}, base)
        if entry:
            status[api_id] = dict(entry, detected=base, models=models)
            save_openai_status(status)
        self._json({"ok": True, "models": models,
                    "overrides": per_api})

    def _agent_chat(self, body):
        self._sse_ignore_broken = True
        self._sse_client_gone = False
        service = AgentService(self._sse, start=self._sse_start, reject=self._err,
                               disconnected=lambda: self._sse_client_gone)
        service.run(body)

    def _sign(self, body):
        mode = "verify" if (body.get("mode") == "verify") else "compute"
        args = [sys.executable, SIGN_SCRIPT,
                "--mode", mode, "--parent-pid", str(os.getpid())]
        one = (body.get("file") or "").strip()
        if one:
            args += ["--file", one]
        try:
            r = subprocess.run(args, cwd=ROOT, capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=300)
            self._json({"ok": r.returncode == 0, "mode": mode,
                        "out": (r.stdout or "")[-8000:], "err": (r.stderr or "")[-4000:]})
        except subprocess.TimeoutExpired:
            self._err(500, "签名任务超时")

    def _events(self):
        q = HUB.add()
        self._sse_start()
        try:
            self._sse("hello", {"ok": True})
            while True:
                try:
                    event, data = q.get(timeout=15)
                    self._sse(event, data)
                except queue.Empty:
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            HUB.drop(q)


__all__ = ["Handler"]
