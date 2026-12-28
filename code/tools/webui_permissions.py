# -*- coding: utf-8 -*-
"""Agent 和 QQ 通过 MCP 读取和修改工作区权限，WebUI 不持久化权限副本。"""
import os
import re
import uuid

from langsmith import tracing_context

from llm.llm_tools import mcp_result, schema_tool
from qq.qq_workspaces import QQ_SPACES
from storage import session_store
from storage.webui_sessions import _session_id, default_workspace, find_workspace, legacy_workspace_id
from tools import dlqq_results, mcp_builtin, mcp_client, webui_mcp as mcp
from web.webui_state import HUB, SESSION_STORE


GET_TOOL = "dlqq_workspace_permission_get"
SET_TOOL = "dlqq_workspace_permission_set"
REPLY_TOOL = "qq_send_reply"
RESOURCE = {
    "chat": "对话", "readonly": "只读", "workspace": "工作区修改",
    "approval": "工作区外审批", "highrisk": "高危需批准", "full": "完全权限",
}
OPERATION = {
    "chat": "对话", "readonly": "只读", "approval": "需要批准",
    "highrisk": "高危需批准", "full": "完全权限",
}
LEVELS = {"resource_mode": RESOURCE, "operation_mode": OPERATION}


def resolve_workspace(requested, sid, session, *, strict=False):
    """已保存的会话以登记的归属为准。QQ 旧会话以 QQ 工作区注册表为准。"""
    requested = str(requested or "").strip()
    saved = str((session or {}).get("workspace_id") or "")
    wid = saved or requested
    if requested.startswith("qq-"):
        wid = requested
    if wid.startswith("qq-"):
        if not QQ_SPACES.owns(wid, sid) or requested != wid:
            raise ValueError("QQ 会话与工作区不匹配")
    elif saved and saved == legacy_workspace_id() and not find_workspace(saved):
        wid = default_workspace()["id"]
    if strict and (not requested or requested != wid):
        raise ValueError("会话所属工作区已变化，请刷新后重试")
    workspace = find_workspace(wid) if wid else default_workspace()
    if not workspace or not workspace.get("path"):
        raise ValueError("当前工作区已不可用，请重新选择")
    return {**workspace, "path": os.path.abspath(workspace["path"])}


def agent_meta(sid, workspace):
    """按钮、QQ 指令、模型工具调用使用同一组 MCP params._meta。"""
    return {"dsh/sessionId": sid or ("adhoc-" + uuid.uuid4().hex),
            "dsh/agentId": "dlqq-llm-agent",
            "dsh/workspace": workspace["path"]}


def _client(meta):
    if not os.path.isdir(meta["dsh/workspace"]):
        raise ValueError("工作区目录不存在，无法读取权限")
    servers = mcp.enabled_mcp_servers()
    by_id = {s["id"]: s for s in servers}
    server = next((by_id[sid] for sid in mcp.BUILTIN_MCP_IDS if sid in by_id), None)
    if not server:
        server = next((s for s in servers if s["name"] == mcp_builtin.SERVER_NAME), None)
    if not server:
        raise mcp_client.MCPError("请在 MCP 页面启用提供工作区权限的 dlqq-mcp 服务器")
    return mcp.ensure_mcp_client(server)


def _call(client, name, args, meta):
    # 权限按钮和 QQ 指令没有模型请求。直接使用同一种结构化工具，不把它加入模型目录。
    if name not in (GET_TOOL, SET_TOOL):
        raise mcp_client.MCPError("权限工具无效")
    fields = ({key: {"type": "string", "enum": list(values)} for key, values in LEVELS.items()}
              if name == SET_TOOL else {})
    schema = {"type": "function", "function": {"name": name, "parameters": {
        "type": "object", "properties": fields, "additionalProperties": False}}}
    tool = schema_tool(schema, lambda uid, values: mcp_result(client, name, values, meta))
    with tracing_context(enabled=False):
        result = tool.invoke(args)
    if not isinstance(result.raw, dict):
        raise mcp_client.MCPError("MCP 权限工具返回格式无效")
    obj = result.raw.get("structuredContent")
    if isinstance(obj, dict) and any(k in obj for k in ("tool", "success", "data")):
        obj = dlqq_results.envelope(result.raw, name)
        if obj is None:
            raise mcp_client.MCPError("MCP 权限工具返回的结构化结果无效")
        if not obj["success"]:
            raise mcp_client.MCPError(obj.get("message") or obj["code"])
        return obj["data"], ""
    text = result.text.strip()
    if result.failed or (name == SET_TOOL and "用户拒绝提升权限" in text):
        raise mcp_client.MCPError(text.splitlines()[0] if text else "MCP 权限请求失败")
    return (obj, "") if isinstance(obj, dict) else ({}, text)


def _parse(data, text, meta):
    # 旧版文本模式只在权限控制路径解析，不参与工具结果的显示。
    fields = {}
    for line in text.splitlines():
        match = re.match(
            r"^\s*(当前工作区|资源权限|操作权限|resource_mode|operation_mode)"
            r"\s*(?:[(（](resource_mode|operation_mode)[)）])?\s*[:：=]\s*(.+?)\s*$", line)
        if match:
            fields[match[2] or match[1]] = match[3]
    root = data.get("workspace") or fields.get("当前工作区")
    if root and os.path.normcase(os.path.normpath(str(root))) != os.path.normcase(
            os.path.normpath(meta["dsh/workspace"])):
        raise mcp_client.MCPError("MCP 返回的工作区与当前会话不一致，请检查工作区设置")
    modes = {}
    for key, label in (("resource_mode", "资源权限"), ("operation_mode", "操作权限")):
        value = str(data.get(key) or fields.get(key) or fields.get(label) or "").strip().lower()
        suffix = re.search(r"[（(]([a-z]+)[）)]$", value)
        mode = suffix[1] if suffix else value
        if key == "operation_mode" and mode not in OPERATION:
            # 服务器可能省略操作等级或返回新等级，内置工具只依赖已识别的资源权限。
            modes[key] = None
            continue
        if mode not in LEVELS[key]:
            raise mcp_client.MCPError(f"MCP 未返回可识别的{label}")
        modes[key] = mode
    return modes


def _read(client, meta):
    result, text = _call(client, GET_TOOL, {}, meta)
    return _parse(result, text, meta)


def notify_change(wid, sid):
    HUB.push("mcp-permissions", {"workspace_id": wid, "session_id": sid})


def workspace_permissions(wid, sid, changes=None):
    """路径只从服务器端注册表解析。按钮和 QQ 指令均由 MCP 负责提权审批。"""
    wid = wid.strip() if isinstance(wid, str) else ""
    sid = _session_id(sid) if isinstance(sid, str) else ""
    if not wid or not sid:
        raise ValueError("请选择有效的工作区和会话")
    if changes is not None:
        if not isinstance(changes, dict) or not changes:
            raise ValueError("请选择要修改的权限")
        for key, mode in changes.items():
            if key not in LEVELS or not isinstance(mode, str) or mode not in LEVELS[key]:
                raise ValueError("无效的 MCP 权限等级")
    session = None
    if not wid.startswith("qq-"):
        # 新建的 Agent 草稿还没有会话文件。已有会话只读取元数据，不加载历史图片。
        with SESSION_STORE.lock:
            if sid in SESSION_STORE.index:
                session = session_store.read_metadata(SESSION_STORE.locate(sid))
                if session.get("kind") != "agent":
                    raise ValueError("该会话不是 Agent 会话")
    workspace = resolve_workspace(wid, sid, session, strict=True)
    meta = agent_meta(sid, workspace)
    client = _client(meta)
    modes = _read(client, meta)
    if changes:
        _call(client, SET_TOOL, changes, meta)
        notify_change(wid, sid)
        modes = _read(client, meta)
        if any(modes[key] != mode for key, mode in changes.items()):
            raise mcp_client.MCPError("MCP 实际权限与请求不一致，请刷新后确认")
    return {"workspace_id": wid, "session_id": sid, **modes}


def local_denial(meta, errors=None):
    """现有内置工具只检查资源权限。未知状态不放行读取或文件发送。"""
    try:
        mode = _read(_client(meta), meta)["resource_mode"]
    except (mcp_client.MCPError, OSError, ValueError) as exc:
        reason = f"无法确认 MCP 资源权限，已停用需要只读权限的内置工具。{exc}"
        if errors is not None and reason not in errors:
            errors.append(reason)
        return reason
    if mode == "chat":
        return "当前资源权限为对话（chat），此内置工具至少需要只读（readonly）权限"
    return ""


def allowed_local_tools(tools, meta, errors):
    replies = [tool for tool in tools if tool["function"]["name"] == REPLY_TOOL]
    if len(replies) == len(tools):
        return tools
    return replies if local_denial(meta, errors) else tools
