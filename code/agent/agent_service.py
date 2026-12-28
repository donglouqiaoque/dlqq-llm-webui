# -*- coding: utf-8 -*-
"""Agent 图的应用入口。HTTP 和 QQ 注入各自的事件接收器，共用会话、权限与模型生命周期。"""
import time

from agent import webui_agent as agent
from agent.agent_catalog import ToolCatalog, ToolExecutor
from agent.agent_history import AgentHistory, restore_checkpoint
from agent.agent_model import WebModelTurn
from llm import context_workflow as compression
from llm.agent_workflow import run_turn
from llm.llm_messages import TurnStopped
from llm.llm_models import _is_context_overflow_text
from llm.turn_checkpoint import TurnSaver
from providers import ollama_client as ollama, openai_models
from qq import qq_service
from storage import webui_sessions as sessions
from tools import agent_tools, webui_openai_tools, webui_permissions as permissions
from tools.webui_mcp import enabled_mcp_servers
from web.webui_state import SESSION_STORE


class AgentService(WebModelTurn):
    """每个请求创建一个实例。浏览器断开只影响事件投递，显式停止才会取消图。"""
    def __init__(self, receive, *, start=None, reject=None, disconnected=lambda: False):
        super().__init__(self._deliver, agent_mode=True)
        self._receiver, self.start, self.reject = receive, start, reject
        self.disconnected = disconnected
        self.history = self.runtime = None
        self.missing_usage = False

    def _deliver(self, event, data):
        if self.qq_turn:
            self.qq_turn.record(event, data)
        self._receiver(event, data)

    def cancelled(self):
        return self.cancel.is_set() or not agent._agent_runtime_current(self.sid, self.runtime)

    def _tools(self, body):
        self.mcp_enabled = str(body.get("mcp_enabled", True)).strip().lower() not in ("0", "false", "off", "no", "")
        ids = body.get("servers") if self.mcp_enabled else []
        self.servers = []
        if isinstance(ids, list) and ids:
            available = {s["id"]: s for s in enabled_mcp_servers()}
            for sid in dict.fromkeys(str(s or "").strip() for s in ids):
                entry = available.get(sid)
                if entry:
                    self.servers.append(entry)
        selected = {str(x) for x in body["tools"]} if isinstance(body.get("tools"), list) else set()
        requested = body.get("local_tools")
        local = agent_tools.definitions_for(requested if isinstance(requested, list) else None)
        if not self.vision:
            local = [t for t in local if t["function"]["name"] != agent_tools.READ_IMAGE]
        wid = self.workspace["id"]
        self.qq_key = str(body.get("qq_reply_key") or "") if wid.startswith("qq-") else ""
        if self.qq_key:
            self.qq_turn = qq_service.QQ.request_turn(self.qq_key, wid, self.sid)
            if not self.qq_turn or self.qq_turn.cancelled.is_set():
                raise TurnStopped()
            if qq_service.QQ.file_sender(self.qq_key, wid, self.sid):
                local = [*local, qq_service.SEND_FILE_TOOL]
            local = [*local, qq_service.QQ_SEND_REPLY_TOOL]
        elif wid.startswith("qq-") and not body.get("compact"):
            self.qq_turn = qq_service.QQTurn(wid, self.sid)
        meta = permissions.agent_meta(self.sid, self.workspace)
        search = webui_openai_tools.ToolSearch() if openai_models.official(self.api) else None
        self.catalog = ToolCatalog(self.servers, selected, local, meta, self.session.get("tool_snapshot"), search)
        self.synchronous = self.qq_turn is not None
        self.bind_model(search=search)
        self.window = None
        if self.backend != "ollama":
            self.window = agent.ContextWindow(self.api, self.tag, key=self.model, session=self.session,
                                              vision=self.vision, cli_info=self.cli_info, turn=self.responses)
        self.meta = {"model": self.label, "server": agent._mcp_servers_label(self.servers),
                     "servers": [s.get("name") or s["id"] for s in self.servers],
                     "tools": len(self.catalog.routes), "thinking": self.thinking,
                     "tool_errors": self.catalog.errors, "backend": self.backend}

    def _begin(self, body, incoming):
        if self.session.get("model_history"):
            incoming = sessions._strip_ui_messages(incoming)
        else:
            incoming = sessions.merge_session_history(self.sid, incoming, body.get("history_start"))
        if not incoming:
            raise ValueError("消息为空")
        pending = self.runtime["claimed"] if self.runtime else []
        wid = self.workspace["id"]
        if self.qq_turn:
            history = list(self.session.get("history") or [])
            history.extend({"role": "user", "content": item["content"], "ts": item["ts"]} for item in pending)
            history.append({"role": "user", "content": incoming[-1]["content"], "ts": self.qq_turn.ts})
            history.append(self.qq_turn.message())
            sessions.save_session({"id": self.sid, "kind": "agent", "workspace_id": wid,
                                   "history": history, "model": self.label})
            self.qq_turn.start(self.runtime)
        elif self.sid and not (self.session.get("history") or self.session.get("model_history")):
            sessions.save_session({"id": self.sid, "kind": "agent", "workspace_id": wid,
                                   "history": incoming, "history_start": 0, "model": self.label,
                                   "servers": [s["id"] for s in self.servers],
                                   "tools": sorted(self.catalog.routes), "mcp_enabled": self.mcp_enabled,
                                   "thinking": self.thinking})
        executor = ToolExecutor(self.catalog, sid=self.sid, workspace=self.workspace, vision=self.vision,
                                qq_key=self.qq_key, cancel=self.cancel)
        self.history = AgentHistory(sid=self.sid, session=self.session, workspace=self.workspace,
                                    runtime=self.runtime, model=self.model, label=self.label,
                                    catalog=self.catalog, executor=executor, window=self.window,
                                    emit=self.emit, disconnected=self.disconnected, qq_turn=self.qq_turn)
        self.saver.persist = self.history.save_checkpoint
        self.history.start(incoming, pending, self.meta)

    def _manual_compact(self):
        agent._agent_runtime_deactivate(self.sid, self.runtime)
        rows = self.session.get("model_history")
        if not rows:
            raise ValueError("当前会话还没有可压缩的历史")
        if not self.window:
            raise ValueError("手动压缩支持 API 和 CLI 模型")
        tools, meta = self.catalog.tools, {}
        before = self.window.measure(rows, tools)
        result = compression.compact_for_context(self.window, rows, tools, force=True, meta=meta,
                                                 workspace=self.workspace, poll=self.poll)
        if result is rows:
            raise ValueError("没有可进一步压缩的历史，已保留当前上下文")
        context = self.window.check(result, tools)
        after = context["used"]
        injected = meta.get("reinjected", {})
        updates = {"tool_catalog_snapshot": sorted(self.catalog.routes), "tool_snapshot": self.catalog.snapshot,
                   "last_context": context, "token_scale": self.window.scale, "token_scale_model": self.model}
        if injected.get("changed"):
            updates.update({k: injected[k] for k in ("context_snapshot", "instruction_snapshot", "instruction_paths")})
            updates["last_time_context"] = time.time()
        if not sessions.save_session_model_history(self.sid, result, updates):
            raise ValueError("无法保存压缩后的会话")
        sessions.clear_agent_checkpoint(self.sid)
        item = compression.compaction_injection_item(
            str(meta.get("summary") or ""), auto=False, items=meta.get("items"), tokens=meta.get("tokens"),
            mode=meta["mode"], pruned_items=meta.get("pruned_items"), pruned_chars=meta.get("pruned_chars"))
        item.update(before=before, after=after)
        self.emit("inject", {"items": [item, *injected.get("items", [])]})
        self.emit("meta", self.meta)
        self.emit("context", context)
        self.emit("done", {"text": "", "compacted": {"before": before, "after": after,
                                                       "removed": max(0, before - after)}})

    def _compact(self, force=False):
        history, tools, meta = self.history, self.catalog.tools, {}
        rows = compression.compact_request(
            self.window, history.messages, tools, emit=self.emit, protected=history.protected,
            poll=self.poll, workspace=self.workspace, force=force, meta=meta)
        if rows is history.messages:
            return False
        history.messages = rows
        history.context = self.window.check(rows, tools)
        history.reinject(meta)
        return meta["after"] < meta["before"]

    def _recover(self, error):
        if not self.window or self.overflow_retried or self.cancel.is_set() or not _is_context_overflow_text(error):
            return False
        self.overflow_retried = True
        return self._compact(force=True)

    def build_request(self, step):
        history, tools = self.history, self.catalog.tools
        if self.window:
            self._compact()
            history.context = self.window.check(history.messages, tools)
            budget = self.window.output
        else:
            total = ollama.model_context(self.tag) or 1000000
            budget = 256000
            for _ in range(2):
                if agent.context_tokens(history.messages, tools) > max(1024, total - budget):
                    history.messages = compression.trim_for_context(history.messages, total, budget)
                used = agent.context_tokens(history.messages, tools)
                budget = min(budget, max(1024, total - used - agent._context_safety(total)))
                if used < max(1024, total - 1024):
                    break
            history.context = {"used": used, "total": total, "output": budget, "model": self.model}
        self.emit("context", history.context)
        rows = sessions.agent_request_messages(history.messages, self.sid, self.vision)
        return rows, tools, self.settings(budget)

    def prepare(self):
        self.history.prepare()

    def record_intent(self, row):
        self.history.record_intent(row)

    def record_result(self, result):
        self.history.record_result(result)

    def after_tools(self):
        self.history.after_tools()

    def accept(self, reply):
        return self.history.accept(reply)

    def snapshot(self):
        return self.history.snapshot()

    def execute(self, call):
        return self.history.executor.execute(call)

    def unavailable(self, name):
        if name in self.catalog.routes:
            return f"工具尚未加载，请先用 tool_search 搜索 {name}，再调用。"
        return super().unavailable(name)

    def on_reply(self, message, usage):
        if self.window and usage:
            self.window.calibrate(usage, self.history.messages, self.catalog.tools)
            self.usage = agent._merge_usage(self.usage, usage)
        elif self.window:
            self.missing_usage = True

    def _run_graph(self):
        reply = run_turn(self)
        done = {"text": reply.text, "end_reason": "completed"}
        if self.usage:
            usage = agent._usage_event(self.usage)
            if self.missing_usage:
                usage["cache_hit"] = None
            done["usage"] = usage
            totals = agent.update_session_usage(self.sid, self.usage, "agent", model=self.model)
            if totals:
                done["session_usage"] = totals
        if self.sid:
            self.emit("keepalive", {})
            self.history.persist(reply)
        self.emit("done", done)

    def run(self, body):
        self.sid = sessions._session_id(body.get("session_id")) or sessions._session_id(body.get("id"))
        try:
            body = SESSION_STORE.resolve_paths(self.sid, body)
            self.resolve_model(str(body.get("model") or "").strip(), body)
            incoming = body.get("messages")
            if not isinstance(incoming, list) or not incoming:
                text = str(body.get("text") or "").strip()
                if not text:
                    raise ValueError("消息不能为空")
                incoming = [{"role": "user", "content": text}]
        except (ValueError, RuntimeError, OSError) as exc:
            if self.reject:
                return self.reject(400, str(exc))
            raise
        if self.start:
            self.start()
        try:
            self.runtime = agent._agent_runtime_register(self.sid)
            if self.runtime:
                self.cancel = self.runtime["cancel"]
            session = sessions.load_session(self.sid) if self.sid else None
            self.workspace = permissions.resolve_workspace(body.get("workspace_id"), self.sid, session)
            kind = "qq" if self.workspace["id"].startswith("qq-") else "agent"
            saved = sessions.load_agent_checkpoint(self.sid) if self.sid else None
            self.saver = TurnSaver(kind, self.sid, saved=saved)
            recovered = self.saver.recovery()
            if recovered and self.runtime:
                acknowledged = set((saved.get("graph") or {}).get("claimed_ids") or [])
                self.runtime["claimed"] = [r for r in self.runtime["claimed"] if r["id"] not in acknowledged]
            restore_checkpoint(recovered, session)
            self.session = session or {}
            self._tools(body)
            if body.get("compact"):
                return self._manual_compact()
            self._begin(body, incoming)
            self._run_graph()
        except Exception as exc:
            if self.history:
                try:
                    self.history.persist()
                except (OSError, TypeError, ValueError):
                    pass  # 存储失败时保留 sidecar，不掩盖原始异常。
            if isinstance(exc, (TurnStopped, compression.CompactionCancelled)) or (self.runtime and self.cancel.is_set()):
                partial = str(exc) if isinstance(exc, TurnStopped) else ""
                self.emit("done", {"text": partial, "stopped": True, "end_reason": "user_stopped"})
            else:
                self.emit("error", {"error": f"{type(exc).__name__}: {exc}"})
        finally:
            try:
                if self.qq_turn:
                    self.qq_turn.finish()
            finally:
                if self.runtime is not None:
                    agent._agent_runtime_unregister(self.sid, self.runtime)
