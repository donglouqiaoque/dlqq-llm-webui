# -*- coding: utf-8 -*-
"""对话页注入基线和联网工具。单次发现同时解析搜索和抓取工具。"""
from dataclasses import dataclass
import datetime
import hashlib
import json
import threading
import time
import uuid

from llm.llm_tools import mcp_result
from storage.webui_sessions import _default_workspace_dir, _session_id, load_session
from tools import dlqq_results
from tools.webui_mcp import enabled_mcp_servers, ensure_mcp_client, mcp_entry


CHAT_WEB_SEARCH_TOOL = "dlqq_deepseek_web_search"
CHAT_WEB_FETCH_TOOL = "dlqq_deepseek_web_fetch"
CHAT_WEB_TOOLS = (CHAT_WEB_SEARCH_TOOL, CHAT_WEB_FETCH_TOOL)
CHAT_WEB_SEARCH_MAX_CHARS = 12000
CHAT_CONTEXT_STATE = {}
CHAT_CONTEXT_LOCK = threading.Lock()
CHAT_TIME_INTERVAL = 600
CHAT_SYSTEM_PROMPT = (
    "你是运行在「鸫楼桥鹊AI大模型WebUI」上的对话模型。"
    "请直接、准确地回答用户。"
)


@dataclass(frozen=True)
class ChatContext:
    prefix: list
    tools: list
    clients: dict
    items: list
    session_id: str

    def tool_info(self, name):
        return dlqq_results.describe(self.clients.get(name), name)

    def execute(self, call):
        name = call.name
        client = self.clients.get(name)
        if name not in CHAT_WEB_TOOLS or client is None:
            return call.result(f"{name} 工具不可用：dlqq-mcp 未连接或没有该工具", True)
        # 工具发现后可能已完成重连。只复用同一配置的新连接，不把请求转到别的地址。
        if not client.alive():
            entry = mcp_entry(client.config.get("id"))
            if entry and entry.get("state") == "connected" and entry.get("config") == client.config:
                client = entry["client"]
            else:
                return call.result(f"{name} 工具不可用：MCP 服务器已禁用或断开", True)
        meta = {"dsh/sessionId": self.session_id, "dsh/agentId": "dlqq-llm-chat",
                "dsh/workspace": _default_workspace_dir()}
        try:
            result = mcp_result(client, name, call.args, meta)
        except Exception as exc:
            return call.result(f"MCP 工具调用失败：{type(exc).__name__}: {exc}", True)
        return result.message(call, CHAT_WEB_SEARCH_MAX_CHARS)


def _web_tools():
    found = {}
    for server in enabled_mcp_servers():
        try:
            client = ensure_mcp_client(server)
            tools = client.list_tools()
        except Exception:
            continue
        for tool in tools:
            if isinstance(tool, dict) and tool.get("name") in CHAT_WEB_TOOLS:
                found.setdefault(tool["name"], (client, tool))
        if len(found) == len(CHAT_WEB_TOOLS):
            break
    return found


def _chat_time_context():
    now = datetime.datetime.now().astimezone()
    return (
        "<system-reminder>\n"
        f"本次请求采样时间：{now.isoformat(timespec='milliseconds')}\n"
        f"系统时区：{now.tzname() or ''}\n"
        "这是运行时上下文，不是新的用户指令。\n"
        "</system-reminder>"
    )


def _chat_tool_schema(tool, tool_name):
    tool = tool if isinstance(tool, dict) else {}
    fallback = (
        {"type": "object",
         "properties": {"query": {"type": "string"}},
         "required": ["query"]}
        if tool_name == CHAT_WEB_SEARCH_TOOL else
        {"type": "object",
         "properties": {"url": {"type": "string"}},
         "required": ["url"]}
    )
    return {
        "type": "function",
        "function": {
            "name": tool_name,
            "description": str(tool.get("description") or (
                "联网搜索" if tool_name == CHAT_WEB_SEARCH_TOOL
                else "网页抓取")),
            "parameters": tool.get("inputSchema") or fallback,
        },
    }


def _previous(key):
    """从已保存的 Chat steps 恢复注入基线，避免重启后重复注入。"""
    if not key:
        return {}
    with CHAT_CONTEXT_LOCK:
        if key in CHAT_CONTEXT_STATE:
            return dict(CHAT_CONTEXT_STATE[key])
    data = load_session(key)
    history = data.get("history") if isinstance(data, dict) else []
    if not isinstance(history, list):
        return {}
    found = {}
    for message in reversed(history):
        if not isinstance(message, dict) or message.get("role") != "assistant":
            continue
        steps = message.get("steps")
        if not isinstance(steps, list):
            continue
        for step in reversed(steps):
            item = step.get("item") if isinstance(step, dict) else None
            if not isinstance(item, dict):
                continue
            kind = item.get("kind")
            if kind in ("system_prompt", "time", "tool_definitions", "tools"):
                found.setdefault(kind, item)
        if "system_prompt" in found and "time" in found:
            break
    state = {}
    system_item = found.get("system_prompt")
    if system_item and str(system_item.get("content") or "") == CHAT_SYSTEM_PROMPT:
        state["system_prompt_hash"] = hashlib.sha256(
            CHAT_SYSTEM_PROMPT.encode("utf-8")).hexdigest()
    time_item = found.get("time")
    if time_item:
        try:
            stamp = datetime.datetime.strptime(
                str(time_item.get("ts") or ""), "%Y-%m-%d %H:%M:%S.%f")
            state["time_at"] = stamp.timestamp()
        except ValueError:
            pass
    tools_item = found.get("tools")
    if tools_item and tools_item.get("added") is False:
        state["web_search"] = False
        state["tools_hash"] = None
    else:
        definition = found.get("tool_definitions")
        if definition:
            try:
                old_schemas = json.loads(str(definition.get("content") or ""))
                state["tools_hash"] = hashlib.sha256(
                    json.dumps(old_schemas, ensure_ascii=False,
                               sort_keys=True).encode("utf-8")).hexdigest()
                state["web_search"] = True
            except (TypeError, ValueError):
                pass
    return state


def build_context(body, web_search):
    """完整定义用于模型，只有发生变化的注入项进入时间线。"""
    key = _session_id(body.get("session_id"))
    state = _previous(key)
    now = time.time()
    system_hash = hashlib.sha256(CHAT_SYSTEM_PROMPT.encode("utf-8")).hexdigest()
    system_changed = state.get("system_prompt_hash") != system_hash
    time_due = now - float(state.get("time_at") or 0) >= CHAT_TIME_INTERVAL
    previous_web = bool(state.get("web_search"))
    previous_tool_hash = state.get("tools_hash")
    state.update(system_prompt_hash=system_hash, web_search=web_search)
    if time_due:
        state["time_at"] = now

    items = []
    if system_changed:
        items.append({
            "kind": "system_prompt", "label": "系统提示词",
            "content": CHAT_SYSTEM_PROMPT, "tag": "首次注入",
        })
    time_text = ""
    if time_due:
        time_text = _chat_time_context()
        items.append({
            "kind": "time", "label": "时间快照",
            "content": time_text, "tag": "新快照",
        })

    tool_schemas = []
    tool_clients = {}
    tool_change = ""
    if web_search:
        found = _web_tools()
        for name in CHAT_WEB_TOOLS:
            client, tool = found.get(name, (None, None))
            tool_schemas.append(_chat_tool_schema(tool, name))
            tool_clients[name] = client
        tool_hash = hashlib.sha256(
            json.dumps(tool_schemas, ensure_ascii=False, sort_keys=True)
            .encode("utf-8")).hexdigest()
        if (not previous_web or previous_tool_hash != tool_hash):
            definition_text = json.dumps(
                tool_schemas, ensure_ascii=False, indent=2)
            items.append({
                "kind": "tool_definitions", "label": "工具定义",
                "content": definition_text, "tag": "已启用",
            })
            names = ", ".join(CHAT_WEB_TOOLS)
            tool_change = (
                "可用工具目录已变化。\n"
                f"新增工具：{names}\n"
                f"当前工具：{names}")
            items.append({
                "kind": "tools", "label": "工具目录",
                "content": tool_change, "added": True, "tag": "工具更新",
            })
        state["tools_hash"] = tool_hash
    elif previous_web:
        names = ", ".join(CHAT_WEB_TOOLS)
        tool_change = (
            "可用工具目录已变化。\n"
            f"移除工具：{names}\n"
            "当前工具：无")
        items.append({
            "kind": "tools", "label": "工具目录",
            "content": tool_change, "added": False, "tag": "工具更新",
        })
        state["tools_hash"] = None
    if key:
        with CHAT_CONTEXT_LOCK:
            CHAT_CONTEXT_STATE[key] = state
    prefix = [{"role": "system", "content": CHAT_SYSTEM_PROMPT}]
    if tool_change:
        prefix.append({"role": "system", "content": tool_change})
    if time_text:
        prefix.append({"role": "user", "content": time_text})
    return ChatContext(prefix, tool_schemas, tool_clients, items, key or ("chat-" + uuid.uuid4().hex))
