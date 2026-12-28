# -*- coding: utf-8 -*-
"""一轮 Agent 的授权工具目录与执行器。模型侧名称只在这里映射回 MCP 原名。"""
import time

from agent.webui_agent import _touched_paths_from_tool_args
from llm.llm_messages import ToolRequest, TurnStopped
from llm.llm_tools import mcp_result
from qq import qq_service
from storage.webui_sessions import save_agent_started_calls, save_read_image
from tools import agent_tools, dlqq_results, mcp_client, webui_openai_tools, webui_permissions as permissions
from tools.webui_mcp import (
    _mcp_public_tools, ensure_mcp_client, find_mcp_server, mcp_entry, mcp_mark_unhealthy, mcp_update_status,
)


def _definitions(snapshot):
    return {t["function"]["name"]: t for t in snapshot.get("tools") or ()
            if isinstance(t, dict) and isinstance(t.get("function"), dict) and t["function"].get("name")}


class ToolCatalog:
    """一份全量快照用于持久化，另为官方 OpenAI 维护本轮可见的检索结果。"""
    def __init__(self, servers, selected, local, meta, previous, search=None):
        self.servers = {s["id"]: s for s in servers}
        self.clients = {}
        self.known = {}
        self.selected = {sid: set(selected) for sid in self.servers}
        self.local = local
        self.meta = meta
        self.errors = []
        self.search = search
        self.snapshot = previous if isinstance(previous, dict) else {}
        self.tools = []
        self.refresh(initial=True)

    @property
    def routes(self):
        return self.snapshot["routes"]

    def tool_info(self, name):
        route = self.routes.get(name)
        if not route:
            return {}
        return dlqq_results.describe(self.clients.get(route["server_id"]), route["raw_name"])

    def _remote(self, sid, server):
        client = self.clients.get(sid)
        if client is None or not client.alive():
            client = self.clients[sid] = ensure_mcp_client(server)
        current = [t for t in client.list_tools() if isinstance(t, dict) and str(t.get("name") or "").strip()]
        names = {t["name"] for t in current}
        selected = self.selected[sid]
        if sid in self.known and names != self.known[sid]:
            # 已知的未勾选工具保持关闭，只自动勾选运行中新出现的工具。
            selected.update(names - self.known[sid])
            mcp_update_status(sid, ok=True, state="connected", error="",
                              tools=_mcp_public_tools(server, current, client))
        selected.intersection_update(names)
        self.known[sid] = names
        chosen = [t for t in current if t["name"] in selected]
        label = server.get("name") or sid
        definitions = mcp_client.openai_tools(chosen, name_fn=lambda raw: mcp_client.public_tool_name(label, raw))
        return [(t["function"]["name"], t, raw["name"]) for raw, t in zip(chosen, definitions, strict=True)]

    def refresh(self, *, initial=False):
        old = _definitions(self.snapshot)
        old_routes = self.snapshot.get("routes") or {}
        by_name, routes = {}, {}
        for sid, server in self.servers.items():
            try:
                rows = self._remote(sid, server)
            except Exception as exc:
                error = f"{server.get('name') or sid}: {exc}"
                if error not in self.errors:
                    self.errors.append(error)
                # 主动禁用或替换的服务器不能从旧工具快照恢复。
                if find_mcp_server(sid) != server:
                    self.clients.pop(sid, None)
                    continue
                # 临时断连只保留该服务器上本轮仍勾选的工具。绝不从快照恢复内置权限。
                rows = []
                for name, route in old_routes.items():
                    if (isinstance(route, dict) and route.get("server_id") == sid and name in old
                            and route.get("raw_name") in self.selected[sid]):
                        rows.append((name, old[name], route["raw_name"]))
            for name, definition, raw in rows:
                if name not in routes:
                    routes[name] = {"server_id": sid, "raw_name": raw}
                    by_name[name] = definition
        for tool in permissions.allowed_local_tools(self.local, self.meta, self.errors):
            name = tool["function"]["name"]
            if name and name not in routes:
                routes[name] = {"server_id": agent_tools.LOCAL_SERVER_ID, "raw_name": name}
                by_name[name] = tool
        if not initial and old == by_name and old_routes == routes:
            return None
        added, removed = sorted(by_name.keys() - old.keys()), sorted(old.keys() - by_name.keys())
        order = [name for name in old if name in by_name] + added
        full = [by_name[n] for n in order]
        self.snapshot = {"selection": sorted(set().union(*self.selected.values())),
                         "tools": full, "routes": routes}
        self.tools = self.search.project(full, routes) if self.search else full
        return added, removed


class ToolExecutor:
    """每批只执行生成请求时已提供的调用，按顺序回填结果并记录实际发出的副作用。"""
    def __init__(self, catalog, *, sid, workspace, vision, qq_key, cancel):
        self.catalog = catalog
        self.sid, self.workspace = sid, workspace
        self.vision, self.qq_key = vision, qq_key
        self.cancel = cancel
        self.started = set()
        self.checkpoint_id = None
        self.touched = []
        self.reconnect = None
        self.image_count = 0

    def begin(self):
        self.started.clear()
        self.checkpoint_id = None
        self.touched.clear()
        self.image_count = 0

    def _start(self, call):
        if self.cancel.is_set():
            raise TurnStopped()
        save_agent_started_calls(self.sid, self.started | {call.id}, checkpoint_id=self.checkpoint_id)
        self.started.add(call.id)

    def _local(self, call):
        name, args = call.name, call.args
        reply = self.qq_key and name == qq_service.QQ_SEND_REPLY_NAME
        denial = "" if reply else permissions.local_denial(self.catalog.meta)
        if denial:
            return denial, True, "", ""
        self._start(call)
        if name == agent_tools.READ_IMAGE:
            try:
                if self.image_count >= 4:
                    raise ValueError("每步最多读取 4 张图片")
                text, fmt, raw = agent_tools.read_image(args, self.workspace["path"], self.vision)
                image_ref, preview = save_read_image(self.sid, fmt, raw)
                self.image_count += 1
                return text, False, image_ref, preview
            except (ValueError, OSError) as exc:
                return f"读取图片失败：{exc}", True, "", ""
        if name == qq_service.SEND_FILE_NAME:
            result = qq_service.QQ.send_workspace_file(self.qq_key, self.workspace["id"], self.sid, args)
        elif reply:
            result = qq_service.QQ.send_qq_reply(self.qq_key, self.workspace["id"], self.sid, args)
        else:
            result = agent_tools.execute(name, args)
        return *result, "", ""

    def _remote(self, call, server, raw):
        sid = server["id"]
        client = self.catalog.clients.get(sid)
        try:
            entry = mcp_entry(sid)
            if not client or not client.alive() or (entry and entry.get("state") in ("reconnecting", "failed")):
                client = self.catalog.clients[sid] = ensure_mcp_client(server)
        except Exception as exc:
            return call.result(*self._remote_error(sid, exc))
        self._start(call)
        try:
            result = mcp_result(client, raw, call.args, self.catalog.meta)
            if not result.failed and raw == permissions.SET_TOOL:
                permissions.notify_change(self.workspace["id"], self.sid)
            return result.message(call)
        except Exception as exc:
            return call.result(*self._remote_error(sid, exc))

    def _remote_error(self, sid, exc):
        text = f"MCP 工具调用失败：{type(exc).__name__}: {exc}"
        client = self.catalog.clients.pop(sid, None)
        if client is not None:
            mcp_mark_unhealthy(sid, text, source=client)
        return text, True

    def wait_for_restart(self):
        server, self.reconnect = self.reconnect, None
        if not server:
            return
        # 构建或烧录会重启服务。只重试健康检查，不重放命令。
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline and not self.cancel.wait(2):
            try:
                client = ensure_mcp_client(server)
                client.ping(timeout=3)
                self.catalog.clients[server["id"]] = client
                break
            except Exception:
                continue

    def execute(self, call: ToolRequest):
        self.wait_for_restart()
        name = call.name
        catalog = self.catalog
        route = catalog.routes.get(name)
        search = catalog.search
        image_ref = preview = ""
        if search and search.catalog and name == webui_openai_tools.SEARCH:
            text, failed = search.run(call.args, call.id)
            catalog.tools = search.definitions()
        elif not route:
            text, failed = f"工具不存在：{name}", True
        else:
            if name != agent_tools.READ_IMAGE:
                self.touched.extend(_touched_paths_from_tool_args(call.args))
            sid = route["server_id"]
            if sid == agent_tools.LOCAL_SERVER_ID:
                text, failed, image_ref, preview = self._local(call)
            else:
                raw, server = route["raw_name"], catalog.servers[sid]
                result = self._remote(call, server, raw)
                if (raw.startswith(("dlqq_build_", "dlqq_rebuild_")) or
                        raw in ("dlqq_erase_download", "dlqq_chip_download", "dlqq_chip_erase")):
                    self.reconnect = server
                return result
        if image_ref:
            result = call.result([{"type": "text", "text": text},
                                  {"type": "image_url", "image_url": {"url": image_ref}}], failed)
            if preview:
                result.artifact = {"image_preview": preview}
            return result
        return call.result(text, failed)
