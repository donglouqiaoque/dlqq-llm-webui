# -*- coding: utf-8 -*-
r"""WebUI 的 MCP 配置、状态、重连与健康监控。"""
import atexit
import json
import threading
import time

from providers import ollama_client as ollama
from tools import dlqq_results, mcp_builtin, mcp_client
from web.webui_state import (
    HUB, MCP_CONFIG_FILE, MCP_LOCK, MCP_STATUS_FILE, MCP_STATUS_LOCK, OLLAMA_URL_FILE,
    ROOT, ensure_cache_dir,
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

BUILTIN_MCP_ID = mcp_builtin.SERVER_ID
BUILTIN_MCP_NAME = mcp_builtin.SERVER_NAME


def builtin_mcp_server():
    """返回内置 MCP 服务器配置；路径全部从工程根动态生成。"""
    return mcp_builtin.config(ROOT)


def _ensure_builtin_mcp(servers):
    """内置服务器缺失时补到列表首位；已有同 ID/同名配置不覆盖用户设置。"""
    for server in servers or []:
        if (server.get("id") == BUILTIN_MCP_ID or
                server.get("name") == BUILTIN_MCP_NAME):
            return list(servers)
    return [builtin_mcp_server()] + list(servers or [])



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
    transport = str(item.get("transport") or ("stdio" if item.get("command") else "http")).lower()
    if transport not in ("stdio", "http"):
        raise ValueError("MCP 传输只能是 stdio 或 http")
    server_id = str(item.get("id") or fallback_id or "").strip()
    if not server_id:
        server_id = "mcp-" + str(int(time.time() * 1000))
    out = {"id": server_id, "name": name, "transport": transport}
    if server_id == BUILTIN_MCP_ID:
        if transport == "http" and item.get("managed") is True:
            return mcp_builtin.config(ROOT, name)
        out["managed"] = False
    if transport == "stdio":
        command = str(item.get("command") or "").strip()
        if not command:
            raise ValueError("STDIO 配置缺少 command")
        out.update(command=command,
                   args=str(item.get("args") or "").strip(),
                   cwd=str(item.get("cwd") or "").strip())
    else:
        url = str(item.get("url") or "").strip()
        if not url:
            raise ValueError("HTTP 配置缺少 url")
        out["url"] = url
    return out


def load_mcp_servers():
    try:
        with open(MCP_CONFIG_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return _ensure_builtin_mcp([])
    servers = data.get("servers") if isinstance(data, dict) else data
    out = []
    for i, item in enumerate(servers if isinstance(servers, list) else []):
        try:
            if isinstance(item, dict) and mcp_builtin.old_default(item):
                item = builtin_mcp_server()
            out.append(_normalize_mcp_server(item, f"mcp-{i + 1}"))
        except ValueError:
            continue
    return _ensure_builtin_mcp(out)


def save_mcp_servers(servers):
    clean = []
    for i, item in enumerate(servers if isinstance(servers, list) else []):
        clean.append(_normalize_mcp_server(item, f"mcp-{i + 1}"))
    clean = _ensure_builtin_mcp(clean)
    with MCP_LOCK:
        ensure_cache_dir()
        with open(MCP_CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump({"servers": clean}, f, ensure_ascii=False, indent=2)
    mcp_reconcile()
    return clean


def _mcp_signature(server):
    return json.dumps(server, ensure_ascii=False, sort_keys=True)


def stop_mcp_client(server_id):
    with MCP_CLIENTS_LOCK:
        entry = MCP_CLIENTS.pop(server_id, None)
    if entry:
        try:
            entry["client"].close()
        except Exception:
            pass


def start_mcp_client(server, force=False):
    """返回常驻 MCP 客户端；配置变化或进程退出时重启。"""
    sid = server["id"]
    sig = _mcp_signature(server)
    with MCP_CLIENTS_LOCK:
        if MCP_MONITOR_STOP.is_set():
            raise mcp_client.MCPError("WebUI 正在退出")
        entry = MCP_CLIENTS.get(sid)
        if (not force and entry and entry.get("signature") == sig and
                entry["client"].alive()):
            entry["state"] = "connected"
            return entry["client"]
        if entry:
            try:
                entry["client"].close()
            except Exception:
                pass
            MCP_CLIENTS.pop(sid, None)
        client = mcp_client.client_for(server, timeout=30)
        MCP_CLIENTS[sid] = {"client": client, "signature": sig,
                            "config": server, "state": "connected",
                            "attempts": 0, "next_retry": 0.0,
                            "last_health": time.time(), "last_error": ""}
        return client


def ensure_mcp_client(server):
    """Agent 取客户端时，已标记断连的连接要强制重建。"""
    with MCP_CLIENTS_LOCK:
        entry = MCP_CLIENTS.get(server["id"])
        bad = bool(entry and entry.get("state") in ("reconnecting", "failed"))
    return start_mcp_client(server, force=bad)


def mcp_entry(sid):
    with MCP_CLIENTS_LOCK:
        return MCP_CLIENTS.get(sid)


def mcp_update_status(sid, **changes):
    with MCP_STATUS_LOCK:
        status = load_mcp_status()
        entry = status.get(sid)
        if not isinstance(entry, dict):
            entry = {}
        entry.update(changes)
        status[sid] = entry
        save_mcp_status(status)
    # MCP 页面和 Agent 页面都需要在断连/重连/工具变化时立即收到通知；
    # 这里通过全局 SSE 广播，前端收到后刷新工具缓存。
    payload = {"server_id": sid}
    for key in ("ok", "state", "tools", "error", "attempts", "last_error"):
        if key in changes:
            payload[key] = changes[key]
    HUB.push("mcp-status", payload)


def _mcp_start_reconnect(sid, server=None):
    """立即在后台重连；同一个服务器同时只允许一个重连线程。"""
    server = server or find_mcp_server(sid)
    if not server:
        return False
    with MCP_CLIENTS_LOCK:
        if MCP_MONITOR_STOP.is_set() or sid in MCP_RECONNECTING:
            return False
        MCP_RECONNECTING.add(sid)
    threading.Thread(target=mcp_reconnect_worker,
                     args=(sid, server, True), daemon=True).start()
    return True


def mcp_mark_unhealthy(sid, error=""):
    with MCP_CLIENTS_LOCK:
        if MCP_MONITOR_STOP.is_set():
            return
        entry = MCP_CLIENTS.get(sid)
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
    _mcp_start_reconnect(sid)


def mcp_reconnect_worker(sid, server, claimed=False):
    with MCP_CLIENTS_LOCK:
        if sid in MCP_RECONNECTING and not claimed:
            return
        MCP_RECONNECTING.add(sid)
        attempts = int((MCP_CLIENTS.get(sid) or {}).get("attempts") or 0)
    client = None
    try:
        # 线程排队期间可能已切换为外部服务、删除配置或退出，不能再启动旧的 JVM。
        with MCP_CLIENTS_LOCK:
            if MCP_MONITOR_STOP.is_set() or find_mcp_server(sid) != server:
                return
            client = start_mcp_client(server, force=True)
        tools = _mcp_public_tools(server, client.list_tools(), client)
        if (mcp_entry(sid) or {}).get("client") is client:
            mcp_update_status(sid, ok=True, state="connected", attempts=0,
                              last_error="", tools=tools, error="")
    except Exception as e:
        with MCP_CLIENTS_LOCK:
            if MCP_MONITOR_STOP.is_set():
                return
            entry = MCP_CLIENTS.get(sid)
            if (entry or {}).get("client") is not client:
                return
            if not entry:
                entry = {}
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
            servers = {s["id"]: s for s in load_mcp_servers()}
        except Exception:
            continue
        for sid, server in servers.items():
            with MCP_CLIENTS_LOCK:
                entry = MCP_CLIENTS.get(sid)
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
                        mcp_mark_unhealthy(
                            sid, f"刷新工具列表失败：{type(e).__name__}: {e}")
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
                                mcp_update_status(sid, ok=True, tools=public, error="")
                    except Exception as e:
                        if mcp_entry(sid) is entry:
                            mcp_mark_unhealthy(sid, f"{type(e).__name__}: {e}")
                        continue
            if not healthy:
                if state not in ("reconnecting", "disconnected", "failed"):
                    mcp_mark_unhealthy(sid, "MCP 连接已断开")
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
    for server in load_mcp_servers():
        try:
            start_mcp_client(server)
        except Exception:
            pass


def mcp_reconcile():
    servers = load_mcp_servers()
    keep = {s["id"]: s for s in servers}
    with MCP_CLIENTS_LOCK:
        stale = [sid for sid, entry in MCP_CLIENTS.items()
                 if sid not in keep or
                 entry.get("signature") != _mcp_signature(keep[sid])]
    for sid in stale:
        stop_mcp_client(sid)
    for server in servers:
        try:
            start_mcp_client(server)
        except Exception:
            pass


def mcp_stop_all():
    MCP_MONITOR_STOP.set()
    with MCP_CLIENTS_LOCK:
        entries = list(MCP_CLIENTS.values())
        MCP_CLIENTS.clear()
    for entry in entries:
        try:
            entry["client"].close()
        except Exception:
            pass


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
    try:
        client = start_mcp_client(server)
        tools = client.list_tools()
        return {"ok": True, "state": "connected",
                "tools": _mcp_public_tools(server, tools, client), "error": ""}
    except Exception as e:
        return {"ok": False, "tools": [], "error": f"{type(e).__name__}: {e}"}


def detect_mcp_servers():
    servers = load_mcp_servers()
    for server in servers:
        result = _mcp_status_one(server)
        if result.get("ok"):
            mcp_update_status(server["id"], ok=True, state="connected",
                              tools=result.get("tools") or [], error="")
        else:
            mcp_mark_unhealthy(server["id"],
                               result.get("error") or "MCP 检测失败")
    return load_mcp_status()


def find_mcp_status(server_id):
    return load_mcp_status().get(server_id) or {}


