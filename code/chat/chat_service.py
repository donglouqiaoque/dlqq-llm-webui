# -*- coding: utf-8 -*-
"""对话页使用共用轮次图。联网只允许一批工具，续答时撤下全部定义。"""
import hashlib
import json

from agent.agent_model import WebModelTurn
from agent.webui_agent import (
    ContextWindow, _merge_usage, _usage_event, openai_model_name, update_session_usage,
)
from chat.chat_context import build_context
from llm.agent_workflow import run_turn
from llm.context_workflow import compact_request
from llm.llm_models import _is_context_overflow_text
from llm.turn_checkpoint import TurnSaver
from storage.webui_sessions import _session_id, load_session, merge_session_history


class ChatService(WebModelTurn):
    def __init__(self, config, body, web_search, emit):
        super().__init__(emit)
        self.body = body
        self.resolve_model(config, body)
        self.bind_model(stream=not web_search)
        self.injection = build_context(body, web_search)
        self.sid = _session_id(body.get("session_id"))
        self.history = merge_session_history(self.sid, body["messages"], body.get("history_start"))
        self.messages = list(self.history)
        self.parts, self.reasons = [], []
        self.window = self.context = self.checkpoint = None
        self.force = self.changed = False
        session = (load_session(self.sid) if self.sid else None) or {}
        self.saver = TurnSaver("chat", self.sid, saved=session.get("chat_checkpoint"), persist=self._save_checkpoint)
        if self.backend == "ollama":
            return
        key = openai_model_name(self.api, self.tag) if self.api else self.model
        self.window = ContextWindow(self.api, self.tag, key=key, cli_info=self.cli_info, turn=self.responses,
                                    session=session, prefix=self.injection.prefix)
        self.current = next((m for m in reversed(self.history) if m.get("role") == "user"), None)
        saved = self.saver.recovery() or {}
        count = saved.get("count")
        if (type(count) is int and 0 < count < len(self.history) and saved.get("model") == key
                and isinstance(saved.get("messages"), list)
                and self._digest(count) == saved.get("digest")):
            self.messages = saved["messages"] + self.history[count:]
            self.checkpoint = session["chat_checkpoint"]

    def _digest(self, count):
        data = json.dumps(self.history[:count], ensure_ascii=False, sort_keys=True)
        return hashlib.sha256(data.encode("utf-8")).hexdigest()

    def _remember(self):
        # 只存被替换的前缀，不重复保存近期图片、本轮问题和临时联网工具结果。
        if not self.history or self.current is not self.history[-1]:
            return
        count = len(self.history)
        end = next((i + 1 for i, row in enumerate(self.messages) if row is self.current), 0)
        if not end:
            return
        while end and count and self.messages[end - 1] is self.history[count - 1]:
            end -= 1
            count -= 1
        if count:
            self.checkpoint = {"count": count, "digest": self._digest(count),
                               "model": self.window.key, "messages": self.messages[:end]}
            self.changed = True

    def snapshot(self):
        if self.changed:
            self.changed = False
            return self.checkpoint
        return None

    def _save_checkpoint(self, data, header):
        self.checkpoint = {**data, "graph": header}
        update_session_usage(self.sid, None, "chat", self.window.key, {"chat_checkpoint": self.checkpoint})

    def build_request(self, step):
        tools = self.current_tools = self.injection.tools if not step else []
        if self.window:
            previous = self.messages
            self.messages = compact_request(
                self.window, previous, tools, emit=self.emit, protected=[self.current],
                force=self.force, poll=self.poll)
            if self.messages is not previous:
                self._remember()
            context = self.window.check(self.messages, tools)
            if self.force and context["used"] >= self.context["used"]:
                raise ValueError("上下文超限，没有更多可安全压缩的历史。请缩短本次输入或调整模型预算。")
            self.context = context
            self.emit("context", context)
        return self.injection.prefix + self.messages, tools, self.settings(body=self.body)

    def _recover(self, error):
        if not self.window or self.force or not _is_context_overflow_text(error):
            return False
        self.force = True
        return True

    def on_reply(self, message, usage):
        self.force = False
        if self.window:
            self.window.calibrate(usage, self.messages, self.current_tools)
        self.usage = _merge_usage(self.usage, usage)
        if (message.tool_calls or message.invalid_tool_calls) and not self.current_tools:
            raise ValueError("模型在未提供工具的步骤返回了工具调用，已停止执行")
        self.parts.append(message.text)
        self.reasons.append(message.additional_kwargs.get("reasoning_content") or "")

    def record_intent(self, row):
        self.messages.append(row)

    def execute(self, call):
        return call.result(*self.injection.execute(call.name, call.args, call.index))

    def record_result(self, result):
        self.messages.append({"role": "tool", "tool_call_id": result.tool_call_id, "content": result.content})

    def run(self):
        if self.injection.items:
            self.emit("inject", {"items": self.injection.items})
        self.emit("meta", {"model": self.label, "config": self.model,
                           "info": {"backend": self.backend, "tools": len(self.injection.tools),
                                    "thinking": bool(self.body.get("thinking"))}})
        run_turn(self)
        data = {"text": "".join(self.parts), "reasoning": "".join(self.reasons)}
        if self.usage:
            data["usage"] = _usage_event(self.usage)
        if self.window:
            totals = update_session_usage(self.sid, self.usage, "chat", self.window.key, {
                "last_context": self.context, "chat_checkpoint": self.checkpoint,
                "token_scale": self.window.scale, "token_scale_model": self.window.key})
            if totals:
                data["session_usage"] = totals
        self.emit("done", data)
