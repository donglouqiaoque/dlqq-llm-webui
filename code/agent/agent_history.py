# -*- coding: utf-8 -*-
"""Agent 的模型上下文、增量注入和步骤恢复。保留既有 JSON 格式，不把图或连接写入会话。"""
from contextlib import nullcontext
from datetime import datetime
import hashlib
import json
import time

from agent import webui_agent as agent
from storage import webui_sessions as sessions


SYSTEM_PROMPT = (
    "你是运行在「鸫楼桥鹊 AI Agent」上的模型。请直接、准确地回答用户。"
    "当前请求如果提供了 tools，只能调用其中真实存在的工具名，不要编造"
    "工具名，也不要把工具调用写进普通文本；没有提供 tools 时不要生成"
    "工具调用。")


def _digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def restore_checkpoint(saved, session):
    """只恢复比当前会话更新的检查点。未配对工具补中断说明，绝不自动重放。"""
    if not saved or not isinstance(session, dict):
        return
    rows = saved.get("messages")
    existing = session.get("model_history")
    if not isinstance(rows, list) or not rows:
        return
    if isinstance(existing, list) and existing and sessions._messages_are_prefix(rows, existing):
        return
    updates = saved.get("updates")
    if isinstance(updates, dict):
        for key in ("last_time_context", "context_snapshot", "instruction_snapshot",
                    "instruction_paths", "tool_catalog_snapshot", "tool_snapshot",
                    "last_context", "last_usage", "usage_totals", "system_prompt_hash",
                    "tools_schema_hash", "token_scale", "token_scale_model"):
            if key in updates:
                session[key] = updates[key]
    session["model_history"] = sessions._repair_interrupted_tool_results(
        rows, saved.get("started_tool_calls") or [])


class AgentHistory:
    def __init__(self, *, sid, session, workspace, runtime, model, label, catalog, executor,
                 window, emit, disconnected, qq_turn):
        self.sid, self.session = sid, session or {}
        self.workspace, self.path = workspace, workspace["path"]
        self.runtime, self.qq_turn = runtime, qq_turn
        self.model, self.label = model, label
        self.catalog, self.executor = catalog, executor
        self.window = window
        self.emit, self.disconnected = emit, disconnected
        self.messages = []
        self.protected = []
        self.context = self.session.get("last_context")
        self.saved = False
        self._last_checkpoint = None
        self.paths = list(dict.fromkeys(p for p in self.session.get("instruction_paths") or []
                                        if isinstance(p, str) and p.strip()))[-200:]
        self.instructions = self.session.get("instruction_snapshot")
        self.sections = self.session.get("context_snapshot")
        self.tool_names = sorted(catalog.routes)
        self.schema_hash = self.session.get("tools_schema_hash")
        try:
            self.clock = float(self.session.get("last_time_context") or 0)
        except (TypeError, ValueError):
            self.clock = 0

    def _schema(self):
        definitions = sorted(self.catalog.tools, key=lambda t: t["function"]["name"])
        text = json.dumps(definitions, ensure_ascii=False, indent=2)
        self.schema_hash = _digest(text)
        return text

    def _instructions(self, *, baseline=False, touched=()):
        self.paths = list(dict.fromkeys([*self.paths, *touched]))[-200:]
        files = agent._workspace_instruction_files(self.path, self.paths, recursive=baseline)
        changes = ({"files": files, "removed": []} if baseline
                   else agent._instruction_changes(files, self.instructions))
        self.instructions = agent._instruction_digest(files)
        self.paths = list(dict.fromkeys([*self.paths, *(f["path"] for f in files if f.get("path"))]))[-200:]
        if changes["files"] or changes["removed"]:
            msg = agent._render_instruction_message(changes["files"], update=not baseline,
                                                    removed=changes["removed"])
            if msg is not None:
                self.messages.append(msg)
        return {"instruction_files": changes["files"], "instruction_removed": changes["removed"],
                "instruction_added": bool(changes["files"] or changes["removed"])}

    def _time(self):
        snapshot = agent._agent_time_message(self.path)
        self.messages.append(snapshot)
        self.clock = time.time()
        return snapshot["content"]

    def _catalog_change(self, added, removed):
        message = agent._render_tool_catalog_message(added, removed, self.tool_names)
        self.messages.append(message)
        return {"kind": "tools", "label": "工具目录", "content": message["content"],
                "added": True, "tag": "工具更新", "note": "已注入新增和移除的工具名称。"}

    def _inject(self, items):
        if items:
            self.emit("inject", {"items": items})

    def start(self, incoming, pending, meta):
        stored = self.session.get("model_history")
        first = not isinstance(stored, list) or not stored
        user = next((m for m in reversed(incoming) if m.get("role") == "user"), None)
        self.query = agent._message_content_text(user) if user else ""
        self.messages = list(incoming) if first else sessions._strip_ui_messages(stored)
        system = {"role": "system", "content": SYSTEM_PROMPT}
        if self.messages and self.messages[0].get("role") == "system" and not first:
            self.messages[0] = system
        else:
            self.messages.insert(0, system)
        added_user = first or (user and (self.qq_turn or not agent._same_model_message(self.messages[-1], user)))
        if user and not first:
            if added_user:
                self.messages.append(user)
            else:
                user = self.messages[-1]
        # 按对象身份定位实际用户消息，时钟和工作区快照也可能使用 user 角色。
        recovered = [{"role": "user", "content": item["content"]} for item in pending
                     if item.get("content") not in (None, "", [])]
        if recovered:
            pos = next((i for i, row in enumerate(self.messages) if row is user), len(self.messages))
            self.messages[pos:pos] = recovered
        self.protected = recovered + ([user] if user else [])

        previous = self.session.get("last_request_model")
        switched = None
        if not first and previous and previous != self.model:
            switched = agent._render_model_switch_message(
                self.session.get("last_request_model_label") or previous, self.label)
            self.messages.append(switched)
        changes = self._instructions(baseline=first or not isinstance(self.instructions, list))
        sections = agent._runtime_context_sections(self.path, self.workspace.get("title") or "")
        runtime_added = first or self.sections != sections
        self.sections = sections
        if runtime_added:
            message = agent._render_runtime_context_message(sections, update=not first)
            if message is not None:
                self.messages.append(message)
        catalog_item = None
        previous_names = self.session.get("tool_catalog_snapshot")
        if not isinstance(previous_names, list):
            previous_names = self.session.get("tools")
        if not first and isinstance(previous_names, list):
            old = {str(n) for n in previous_names if str(n).strip()}
            new = set(self.tool_names)
            if old != new:
                catalog_item = self._catalog_change(sorted(new - old), sorted(old - new))
        stamp = self._time() if first or (added_user and time.time() - self.clock >= 600) else ""

        # 在 meta 开放新插话之前恢复上次未领取的消息。
        definitions = self._schema()
        self.emit("meta", meta)
        items = []
        tag = "首次注入" if first else "已更新"
        if self.session.get("system_prompt_hash") != _digest(SYSTEM_PROMPT):
            items.append({"kind": "system_prompt", "label": "系统提示词", "content": SYSTEM_PROMPT, "tag": tag})
        if self.session.get("tools_schema_hash") != self.schema_hash:
            items.append({"kind": "tool_definitions", "label": "工具定义", "content": definitions, "tag": tag})
        items.extend(agent._agent_injection_items(
            self.workspace, self.path, first_request=first, time_snapshot=stamp,
            runtime_sections=sections, runtime_added=runtime_added, **changes))
        if catalog_item:
            items.append(catalog_item)
        if switched:
            items.append({"kind": "model_switch", "label": "模型切换", "content": switched["content"],
                          "added": True, "tag": "模型切换", "note": "实际请求模型变化，已追加模型切换上下文。"})
        self._inject(items)

    def _drain(self, reply=None):
        # 结束入口和领取插话必须共用同一次锁操作，不能先检测再关闭。
        with self.qq_turn.lock if self.qq_turn else nullcontext():
            items = agent._agent_take_steering(self.sid, self.runtime, finish_if_empty=reply is not None)
        if items and reply and (reply.text or reply.reasoning):
            self.messages.append(reply.assistant())
        for item in items:
            if item.get("content") in (None, "", []):
                continue
            row = {"role": "user", "content": item["content"]}
            self.messages.append(row)
            self.protected.append(row)
            self.emit("steer", {"content": item["content"], "ts": item.get("ts") or "",
                                "id": item.get("id") or ""})
        return bool(items)

    def accept(self, reply):
        if self._drain(reply):
            return False
        if reply.text or reply.reasoning:
            self.messages.append(reply.assistant())
        return True

    def prepare(self):
        self._drain()
        changed = self.catalog.refresh()
        if changed is not None:
            self._schema()
            self.tool_names = sorted(self.catalog.routes)
            added, removed = changed
            if added or removed:
                self._inject([self._catalog_change(added, removed)])
        if time.time() - self.clock >= 600:
            self._inject(agent._agent_injection_items(self.workspace, self.path, time_snapshot=self._time()))

    def record_intent(self, row):
        self.executor.begin()
        self.results = []
        self.messages.append(row)

    def record_result(self, result):
        self.messages.append({"role": "tool", "tool_call_id": result.tool_call_id, "content": result.content})
        if not self.window:
            self.results.append((result.name, result.text))

    def after_tools(self):
        self.executor.wait_for_restart()
        if not self.window:  # 本地 Ollama/Qwen 需要补一条用户消息才能继续。
            results = "\n\n".join(f"【{name}】\n{text}" for name, text in self.results)
            self.messages.append({"role": "user", "content":
                                  f"用户请求：{self.query}\n\n工具执行结果：\n{results}\n\n请根据以上工具结果继续完成用户请求。"})
        if self.executor.touched:
            changes = self._instructions(touched=self.executor.touched)
            self._inject(agent._agent_injection_items(self.workspace, self.path, **changes))

    def reinject(self, meta):
        snapshots = meta.get("reinjected") or {}
        if snapshots.get("changed"):
            self.instructions = snapshots["instruction_snapshot"]
            self.sections = snapshots["context_snapshot"]
            self.paths = snapshots["instruction_paths"]
            self.clock = time.time()
        self._last_checkpoint = None

    def _updates(self):
        return {"last_time_context": self.clock, "context_snapshot": self.sections,
                "instruction_snapshot": self.instructions, "instruction_paths": self.paths,
                "tool_catalog_snapshot": self.tool_names, "tool_snapshot": self.catalog.snapshot,
                "last_context": self.context, "system_prompt_hash": _digest(SYSTEM_PROMPT),
                "tools_schema_hash": self.schema_hash, "token_scale": self.window.scale if self.window else 1.0,
                "token_scale_model": self.model}

    def snapshot(self):
        if not self.sid or not self.messages:
            return None
        signature = (len(self.messages), len(self.executor.started), self.schema_hash,
                     self.window.scale if self.window else None)
        if signature == self._last_checkpoint:
            return None
        self._last_checkpoint = signature
        return {"messages": list(self.messages), "updates": self._updates(),
                "started_tool_calls": sorted(self.executor.started),
                "claimed_ids": [item["id"] for item in self.runtime["claimed"]] if self.runtime else []}

    def save_checkpoint(self, data, header):
        if not agent._agent_runtime_current(self.sid, self.runtime):
            return
        header["claimed_ids"] = data["claimed_ids"]
        if not sessions.save_agent_checkpoint(self.sid, data["messages"], data["updates"],
                                              data["started_tool_calls"], graph=header):
            raise OSError("无法保存 Agent 检查点，已暂停执行后续工具")
        self.executor.checkpoint_id = header["checkpoint_id"]
        agent._agent_ack_steering(self.sid, self.runtime)

    def persist(self, reply=None):
        if self.saved or not self.sid or not self.messages or not agent._agent_runtime_current(self.sid, self.runtime):
            return
        rows = sessions._repair_interrupted_tool_results(self.messages, self.executor.started)
        updates = self._updates()
        updates.update(workspace_id=self.workspace["id"],
                       title=self.session.get("title") or sessions.session_title(rows),
                       last_request_model=self.model, last_request_model_label=self.label)
        if reply and reply.text and not self.qq_turn and self.disconnected():
            history = list((sessions.load_session(self.sid) or {}).get("history") or [])
            last = history[-1] if history else None
            if not (isinstance(last, dict) and last.get("role") == "assistant" and last.get("content") == reply.text):
                history.append({"role": "assistant", "content": reply.text,
                                "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]})
                updates["history"] = history
        if sessions.save_session_model_history(self.sid, rows, updates):
            self.saved = True
            agent._agent_ack_steering(self.sid, self.runtime)
            sessions.clear_agent_checkpoint(self.sid)
