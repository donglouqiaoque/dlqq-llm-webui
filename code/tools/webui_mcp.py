# -*- coding: utf-8 -*-
r"""WebUI 的 MCP 配置、状态、重连与健康监控。"""
import atexit
from concurrent.futures import Future
import json
import threading
import time

from core import cache_layout
from providers import ollama_client as ollama
from tools import dlqq_results, mcp_builtin, mcp_client
from web.webui_state import (
    HUB, MCP_CONFIG_FILE, MCP_LOCK, MCP_STATUS_FILE, MCP_STATUS_LOCK, OLLAMA_URL_FILE,
    ensure_cache_dir,
)


MCP_CLIENTS = {}
MCP_CLIENTS_LOCK = threading.RLock()
MCP_RECONNECT_BASE = 0.5
MCP_RECONNECT_MAX = 30.0
MCP_HEALTH_INTERVAL = 2.0
MCP_MONITOR_INTERVAL = 0.5
MCP_MONITOR_STOP = threading.Event()
MCP_MONITOR_THREAD = None
MCP_RECONNECTING = set()

BUILTIN_MCP_IDS = (mcp_builtin.SERVER_ID, mcp_builtin.HTTP_ID)


def builtin_mcp_servers():
    return [mcp_builtin.stdio_config(), mcp_builtin.http_config()]


def enabled_mcp_servers():
    """所有自动连接和工具发现入口都只使用全局已启用的配置。"""
    return [s for s in load_mcp_servers() if mcp_client.is_enabled(s)]


def load_ollama_url():
    try:
        with open(OLLAMA_URL_FILE, "r", encoding="utf-8") as f:
            value = f.read().strip()
        if value:
            ollama.set_base_url(value)
    except (OSError, ValueError):
        pass


def _normalize_mcp_server(item, fallback_id=""):
    if not isinstance(item, dict):
        raise ValueError("MCP 配置必须是对象")
    name = str(item.get("name") or "").strip()
    if not name:
        raise ValueError("MCP 配置缺少名称")
    transport = mcp_client.transport_for(item)
    if transport not in ("stdio", "http"):
        raise ValueError("MCP 传输只能是 stdio 或 http")
    server_id = str(item.get("id") or fallback_id or "").strip()
    if not server_id:
        server_id = "mcp-" + str(int(time.time() * 1000))
    enabled = item.get("enabled", server_id != mcp_builtin.HTTP_ID)
    if not isinstance(enabled, bool):
        raise ValueError("MCP 启用状态必须是布尔值")
    out = {"id": server_id, "name": name, "transport": transport, "enabled": enabled}
    if transport == "stdio":
        command = str(item.get("command") or "").strip()
        if not command:
            raise ValueError("STDIO 配置缺少 command")
        # 已保存的内置预设可能来自另一平台。只适配预设的 Java 路径，保留自定义命令和开关。
        if server_id == mcp_builtin.SERVER_ID and command in (
                mcp_builtin.RUNTIME + "/java/bin/java.exe", mcp_builtin.RUNTIME + "/java/bin/java"):
            command = mcp_builtin.java_command()
        out.update(command=command,
                   args=str(item.get("args") or "").strip(),
                   cwd=str(item.get("cwd") or "").strip())
        if mcp_builtin.unavailable(out):
            out["enabled"] = False
    else:
        out["url"] = mcp_client.http_url(item)
        if server_id in BUILTIN_MCP_IDS:
            out["result_format"] = "json"
    return out


def _upgrade_mcp_servers(servers):
    """旧版共用了一个 ID。拆分两种传输，保留用户的自定义命令、地址和其他服务器。"""
    out = []
    for item in servers:
        if not isinstance(item, dict):
            continue
        if mcp_builtin.old_default(item):
            item = mcp_builtin.stdio_config()
        elif item.get("id") == mcp_builtin.SERVER_ID and mcp_client.transport_for(item) == "http":
            item = {**mcp_builtin.http_config(), **item, "id": mcp_builtin.HTTP_ID}
            if item.get("name") == mcp_builtin.SERVER_NAME:
                item["name"] = mcp_builtin.HTTP_ID
            if not str(item.get("url") or "").strip():
                item["url"] = mcp_builtin.DEFAULT_URL
        out.append(item)
    by_id = {s.get("id"): s for s in out}
    presets = [by_id.get(s["id"], s) for s in builtin_mcp_servers()]
    return presets + [s for s in out if s.get("id") not in BUILTIN_MCP_IDS]


def load_mcp_servers():
    try:
        with open(MCP_CONFIG_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return builtin_mcp_servers()
    except (OSError, ValueError):
        # 读取失败不能误启用被用户禁用的进程。
        return []
    servers = data.get("servers") if isinstance(data, dict) else data
    if not isinstance(servers, list):
        return []
    if not isinstance(data, dict) or data.get("version") != 2:
        servers = _upgrade_mcp_servers(servers)
    out = []
    for i, item in enumerate(servers):
        try:
            out.append(_normalize_mcp_server(item, f"mcp-{i + 1}"))
        except ValueError:
            continue
    return out


def _write_mcp_servers(servers):
    # 新格式允许主动删除预设，保存后不会在下一次读取时重新启用。
    cache_layout.atomic_json(MCP_CONFIG_FILE, {"version": 2, "servers": servers}, indent=2)


def save_mcp_servers(servers):
    if not isinstance(servers, list):
        raise ValueError("MCP 服务器配置必须是列表")
    clean = [_normalize_mcp_server(item, f"mcp-{i + 1}") for i, item in enumerate(servers)]
    if len({s["id"] for s in clean}) != len(clean):
        raise ValueError("MCP 服务器 ID 重复")
    with MCP_LOCK:
        _write_mcp_servers(clean)
    mcp_reconcile()
    return clean


def set_mcp_enabled(sid, enabled):
    """单独保存开关，不提交表单草稿，也不覆盖其他服务器。"""
    if not isinstance(enabled, bool):
        raise ValueError("MCP 启用状态必须是布尔值")
    with MCP_LOCK:
        servers = load_mcp_servers()
        target = next((s for s in servers if s["id"] == sid), None)
        if not target:
            raise ValueError("MCP 服务器不存在")
        if enabled and mcp_builtin.unavailable(target):
            raise ValueError("此安装包不含内置 MCP，请配置外部服务或安装完整包")
        target["enabled"] = enabled
        _write_mcp_servers(servers)
    mcp_reconcile()
    return target


def _mcp_signature(server):
    return json.dumps(server, ensure_ascii=False, sort_keys=True)


def stop_mcp_client(server_id):
    with MCP_CLIENTS_LOCK:
        entry = MCP_CLIENTS.pop(server_id, None)
    _close_client(entry)


def _close_client(entry):
    if entry and entry.get("client"):
        try:
            entry["client"].close()
        except Exception:
            pass


def start_mcp_client(server, force=False):
    """复用有效连接。重建 HTTP 客户端时仅对目标 URL 重新握手。"""
    if not mcp_client.is_enabled(server):
        raise mcp_client.MCPError("MCP 服务器已禁用")
    sid = server["id"]
    sig = _mcp_signature(server)
    with MCP_CLIENTS_LOCK:
        if MCP_MONITOR_STOP.is_set():
            raise mcp_client.MCPError("WebUI 正在退出")
        entry = MCP_CLIENTS.get(sid)
        same = entry and entry.get("signature") == sig
        if (not force and same and entry.get("state") == "connected"
                and entry["client"].alive()):
            return entry["client"]
        # 多个会话共用一次握手。等待离线 HTTP 地址时不占用整个 MCP 客户端表的锁。
        pending = entry.get("pending") if same else None
        if not pending:
            # 运行中的会话可能仍持有切换传输前的配置，不能据此恢复旧 URL 或 STDIO 进程。
            if find_mcp_server(sid) != server:
                raise mcp_client.MCPError("MCP 服务器配置已更改或删除")
            ready = Future()
            slot = {"signature": sig, "config": server, "state": "connecting", "pending": ready}
            MCP_CLIENTS[sid] = slot
    if pending:
        return pending.result()
    try:
        _close_client(entry)
        client = mcp_client.client_for(server, timeout=30)
        with MCP_CLIENTS_LOCK:
            if (MCP_CLIENTS.get(sid) is not slot or MCP_MONITOR_STOP.is_set()
                    or find_mcp_server(sid) != server):
                client.close()
                raise mcp_client.MCPError("MCP 配置已更改或连接已关闭")
            slot.pop("pending")
            slot.update(client=client, state="connected", attempts=0, next_retry=0.0,
                        last_health=time.time(), last_error="")
    except Exception as exc:
        with MCP_CLIENTS_LOCK:
            if MCP_CLIENTS.get(sid) is slot:
                MCP_CLIENTS.pop(sid)
        ready.set_exception(exc)
        raise
    ready.set_result(client)
    return client


def ensure_mcp_client(server):
    """对话、Agent 和 QQ 共用重连结果，避免每次取权限或工具时绕过退避。"""
    with MCP_CLIENTS_LOCK:
        entry = MCP_CLIENTS.get(server["id"])
        if (server.get("transport") == "http" and entry and entry.get("state") == "reconnecting"
                and entry.get("next_retry", 0) > time.time()):
            raise mcp_client.MCPError(entry.get("last_error") or "MCP HTTP 正在重连")
    return start_mcp_client(server)


def mcp_entry(sid):
    with MCP_CLIENTS_LOCK:
        return MCP_CLIENTS.get(sid)


def mcp_update_status(sid, **changes):
    with MCP_STATUS_LOCK:
        server = find_mcp_server(sid)
        if not server:
            return
        if not mcp_client.is_enabled(server):
            changes = _disabled_status()
        status = load_mcp_status()
        entry = status.get(sid)
        if not isinstance(entry, dict):
            entry = {}
        entry.update(changes)
        status[sid] = entry
        save_mcp_status(status)
    # MCP 页面和 Agent 页面都需要在断连/重连/工具变化时立即收到通知；
    # 这里通过全局 SSE 广播，前端收到后刷新工具缓存。
    payload = {"server_id": sid, "enabled": mcp_client.is_enabled(server)}
    for key in ("ok", "state", "tools", "error", "attempts", "last_error"):
        if key in changes:
            payload[key] = changes[key]
    HUB.push("mcp-status", payload)


def _mcp_start_reconnect(sid, server=None):
    """立即在后台重连；同一个服务器同时只允许一个重连线程。"""
    server = server or find_mcp_server(sid)
    if not server or not mcp_client.is_enabled(server):
        return False
    with MCP_CLIENTS_LOCK:
        if MCP_MONITOR_STOP.is_set() or sid in MCP_RECONNECTING:
            return False
        MCP_RECONNECTING.add(sid)
    threading.Thread(target=mcp_reconnect_worker,
                     args=(sid, server, True), daemon=True).start()
    return True


def mcp_mark_unhealthy(sid, error="", *, source=None):
    server = find_mcp_server(sid)
    if not server or not mcp_client.is_enabled(server):
        return
    with MCP_CLIENTS_LOCK:
        if MCP_MONITOR_STOP.is_set():
            return
        entry = MCP_CLIENTS.get(sid)
        if source is not None and (entry or {}).get("client") is not source:
            return
        if entry and entry.get("state") in ("connecting", "reconnecting"):
            return
        if not entry:
            entry = {"attempts": 0}
            MCP_CLIENTS[sid] = entry
        entry["state"] = "reconnecting"
        entry["last_error"] = str(error or "")
        entry["next_retry"] = 0.0
        attempts = int(entry.get("attempts") or 0)
        entry["attempts"] = attempts
    mcp_update_status(sid, state="reconnecting", attempts=attempts,
                      last_error=entry["last_error"], ok=False,
                      error=entry["last_error"])
    # 发现断连后立即重连，不等下一次工具调用，也不等退避计时。
    _mcp_start_reconnect(sid, server)


def mcp_reconnect_worker(sid, server, claimed=False):
    with MCP_CLIENTS_LOCK:
        if sid in MCP_RECONNECTING and not claimed:
            return
        MCP_RECONNECTING.add(sid)
        attempts = int((MCP_CLIENTS.get(sid) or {}).get("attempts") or 0)
    client = None
    try:
        # 线程排队期间可能已更改地址、删除配置或退出，不再连接旧配置。
        if (MCP_MONITOR_STOP.is_set() or not mcp_client.is_enabled(server)
                or find_mcp_server(sid) != server):
            return
        client = start_mcp_client(server)
        tools = _mcp_public_tools(server, client.list_tools(), client)
        entry = mcp_entry(sid)
        if entry and entry.get("client") is client and entry["state"] == "connected":
            entry["http_tools"] = tools
            mcp_update_status(sid, ok=True, state="connected", attempts=0,
                              last_error="", tools=tools, error="")
    except Exception as e:
        with MCP_CLIENTS_LOCK:
            if MCP_MONITOR_STOP.is_set() or find_mcp_server(sid) != server:
                return
            entry = MCP_CLIENTS.get(sid)
            if (entry or {}).get("client") is not client or (entry and entry.get("pending")):
                return
            if not entry:
                entry = {"signature": _mcp_signature(server), "config": server}
                MCP_CLIENTS[sid] = entry
            attempts += 1
            entry["attempts"] = attempts
            entry["last_error"] = f"{type(e).__name__}: {e}"
            # 不永久进入 failed：MCP 可能稍后恢复，保持自动重连，最大退避 30 秒。
            entry["state"] = "reconnecting"
            entry["next_retry"] = time.time() + min(
                MCP_RECONNECT_MAX, MCP_RECONNECT_BASE * (2 ** min(attempts - 1, 6)))
        mcp_update_status(sid, ok=False,
                          state=entry.get("state") or "reconnecting",
                          attempts=entry.get("attempts") or 0,
                          last_error=entry.get("last_error") or "",
                          error=entry.get("last_error") or "")
    finally:
        with MCP_CLIENTS_LOCK:
            MCP_RECONNECTING.discard(sid)


def mcp_supervise_loop():
    while not MCP_MONITOR_STOP.wait(MCP_MONITOR_INTERVAL):
        try:
            servers = {s["id"]: s for s in enabled_mcp_servers()}
        except Exception:
            continue
        for sid, server in servers.items():
            with MCP_CLIENTS_LOCK:
                entry = MCP_CLIENTS.get(sid)
                if sid in MCP_RECONNECTING or (entry and entry.get("pending")):
                    continue
            if not entry:
                _mcp_start_reconnect(sid, server)
                continue
            state = entry.get("state") or "connected"
            client = entry.get("client")
            healthy = bool(client and client.alive())
            # MCP 服务端会在工具增删时发 notifications/tools/list_changed；
            # 收到后立即重新拉取工具列表并广播，不必等断连或下一次工具调用。
            if healthy and client is not None and state == "connected":
                try:
                    notifications = client.take_notifications()
                except (AttributeError, RuntimeError, ValueError):
                    notifications = []
                if any(isinstance(item, dict) and
                       item.get("method") == "notifications/tools/list_changed"
                       for item in notifications):
                    try:
                        tools = client.list_tools()
                        mcp_update_status(
                            sid, ok=True, state="connected",
                            tools=_mcp_public_tools(server, tools, client), error="")
                    except Exception as e:
                        mcp_mark_unhealthy(sid, f"刷新工具列表失败：{type(e).__name__}: {e}", source=client)
                        continue
            if healthy and state == "connected" and isinstance(client, mcp_client.HttpMCPClient):
                now = time.time()
                if now - float(entry.get("last_health") or 0) >= MCP_HEALTH_INTERVAL:
                    try:
                        tools = client.check_tools(timeout=2)
                        entry["last_health"] = now
                        if tools is not None and mcp_entry(sid) is entry:
                            public = _mcp_public_tools(server, tools, client)
                            if public != entry.get("http_tools"):
                                entry["http_tools"] = public
                                mcp_update_status(sid, ok=True, state="connected", attempts=0,
                                                  last_error="", tools=public, error="")
                    except Exception as e:
                        mcp_mark_unhealthy(sid, f"{type(e).__name__}: {e}", source=client)
                        continue
            if not healthy:
                if state not in ("reconnecting", "disconnected", "failed"):
                    mcp_mark_unhealthy(sid, "MCP 连接已断开", source=client)
                elif time.time() >= float(entry.get("next_retry") or 0):
                    _mcp_start_reconnect(sid, server)
                continue
            if state in ("reconnecting", "disconnected", "failed"):
                if time.time() >= float(entry.get("next_retry") or 0):
                    _mcp_start_reconnect(sid, server)


def mcp_monitor_start():
    global MCP_MONITOR_THREAD
    MCP_MONITOR_STOP.clear()
    if MCP_MONITOR_THREAD and MCP_MONITOR_THREAD.is_alive():
        return
    MCP_MONITOR_THREAD = threading.Thread(target=mcp_supervise_loop, daemon=True)
    MCP_MONITOR_THREAD.start()


def mcp_start_all():
    MCP_MONITOR_STOP.clear()
    mcp_reconcile()


def mcp_reconcile():
    servers = load_mcp_servers()
    keep = {s["id"]: s for s in servers if mcp_client.is_enabled(s)}
    with MCP_CLIENTS_LOCK:
        stale = [sid for sid, entry in MCP_CLIENTS.items()
                 if sid not in keep or
                 entry.get("signature") != _mcp_signature(keep[sid])]
    for sid in stale:
        stop_mcp_client(sid)
    for server in servers:
        sid = server["id"]
        if sid not in keep:
            if sid in stale or find_mcp_status(sid).get("state") != "disabled":
                mcp_update_status(sid, **_disabled_status())
        elif not mcp_entry(sid):
            _mcp_start_reconnect(sid, server)


def mcp_stop_all():
    MCP_MONITOR_STOP.set()
    with MCP_CLIENTS_LOCK:
        entries = list(MCP_CLIENTS.values())
        MCP_CLIENTS.clear()
    for entry in entries:
        _close_client(entry)


atexit.register(mcp_stop_all)


def find_mcp_server(server_id):
    for item in load_mcp_servers():
        if item.get("id") == server_id:
            return item
    return None


def load_mcp_status():
    try:
        with open(MCP_STATUS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _disabled_status():
    return {"ok": False, "state": "disabled", "attempts": 0, "last_error": "", "tools": [], "error": ""}


def mcp_status_for(servers):
    """忽略已删除或已禁用服务器遗留的检测结果。"""
    saved = load_mcp_status()
    with MCP_CLIENTS_LOCK:
        connecting = set(MCP_RECONNECTING)
    result = {}
    for server in servers:
        sid = server["id"]
        status = saved.get(sid) or {}
        if not mcp_client.is_enabled(server):
            result[sid] = _disabled_status()
        elif status and status.get("state") != "disabled":
            result[sid] = status
        elif sid in connecting:
            # 刚启用时后台正在握手，页面无需再请求工具并等待同一次握手。
            result[sid] = {"ok": False, "state": "connecting", "tools": []}
    return result


def save_mcp_status(status):
    try:
        ensure_cache_dir()
        with MCP_LOCK:
            with open(MCP_STATUS_FILE, "w", encoding="utf-8") as f:
                json.dump(status, f, ensure_ascii=False, indent=2)
    except OSError:
        pass


def _mcp_public_tools(server, tools, client):
    """MCP 状态里的工具统一附带模型侧稳定公共名（mcp__server__raw）。"""
    server_name = str((server or {}).get("name") or
                      (server or {}).get("id") or "")
    out = []
    for tool in tools or []:
        if not isinstance(tool, dict):
            continue
        raw_name = str(tool.get("name") or "").strip()
        if not raw_name:
            continue
        out.append({
            "name": raw_name,
            "public_name": mcp_client.public_tool_name(server_name, raw_name),
            "description": tool.get("description") or "",
            **dlqq_results.describe(client, raw_name),
        })
    return out


def _mcp_status_one(server, timeout=20):
    if not mcp_client.is_enabled(server):
        return _disabled_status()
    try:
        client = start_mcp_client(server)
        tools = client.list_tools()
        return {"ok": True, "state": "connected",
                "tools": _mcp_public_tools(server, tools, client), "error": ""}
    except Exception as e:
        return {"ok": False, "tools": [], "error": f"{type(e).__name__}: {e}"}


def detect_mcp_servers():
    for server in enabled_mcp_servers():
        result = _mcp_status_one(server)
        if result.get("ok"):
            mcp_update_status(server["id"], ok=True, state="connected",
                              tools=result.get("tools") or [], error="")
        else:
            mcp_mark_unhealthy(server["id"],
                               result.get("error") or "MCP 检测失败")
    return mcp_status_for(load_mcp_servers())


def find_mcp_status(server_id):
    return load_mcp_status().get(server_id) or {}


