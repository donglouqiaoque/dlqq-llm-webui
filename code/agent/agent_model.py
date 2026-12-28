# -*- coding: utf-8 -*-
"""对话、Agent 和 QQ 共用的模型路由、参数配置、取消和安全重试中间件。"""
from threading import Event
import time

from agent import webui_agent as agent
from llm.agent_workflow import TurnMiddleware
from llm.llm_models import ApiChatModel, ChatStreamError, CliChatModel, OllamaChatModel, StreamInterrupted
from providers import cli_client, ollama_client as ollama, openai_client, openai_models, openai_responses


class WebModelTurn(TurnMiddleware):
    def __init__(self, receive, *, agent_mode=False):
        super().__init__(receive)
        self.agent_mode = agent_mode
        self.cancel = Event()
        self.last_ping = time.monotonic()
        self.stream_retries = 0
        self.overflow_retried = False
        self.qq_turn = None
        self.usage = None

    def progress(self, event, data):
        if event in ("tool_pending", "tool", "tool_result"):
            source = self.catalog if self.agent_mode else self.injection
            data = {**data, **source.tool_info(data["name"])}
        super().progress(event, data)

    def cancelled(self):
        return self.cancel.is_set()

    def poll(self):
        if time.monotonic() - self.last_ping >= 15:
            self.emit("keepalive", {})
            self.last_ping = time.monotonic()
        return self.cancelled()

    def resolve_model(self, model, body):
        self.model = model
        self.requested_thinking = body.get("thinking")
        self.configure_thinking = self.agent_mode or "thinking" in body
        self.api = self.cli_info = None
        self.thinking_info = {}
        if model.startswith("api:"):
            api_id, self.tag = agent.parse_openai_model(model)
            if not api_id or not self.tag:
                raise ValueError("API 模型名不合法")
            self.api = api = agent.find_openai_api(api_id)
            if not api:
                raise ValueError("API 服务不存在，请先在 API 页保存")
            info = next((m for m in agent.openai_models_for(api) if m.get("name") == self.tag), None)
            if self.agent_mode and (not info or info.get("tool_use") == "none"):
                raise ValueError("这个 API 模型不支持工具调用或未检测到")
            openai_client.api_key(api)
            self.vision = "image" in ((info or {}).get("input_modalities") or [])
            self.backend, self.label = "openai", f"{api['name']}/{self.tag}"
            self.thinking_info = agent.openai_model_thinking(api, self.tag)
        elif model.startswith("cli:"):
            self.cli_info = cli_client.model_info(model)
            if self.agent_mode and self.cli_info.get("tool_use") == "none":
                raise ValueError("这个 CLI 模型未启用工具调用")
            self.vision = "image" in (self.cli_info.get("input_modalities") or [])
            self.backend, self.tag, self.label = "cli", model, self.cli_info["label"] if self.agent_mode else model
            self.thinking_info = self.cli_info.get("thinking") or {}
        else:
            if not ollama.is_remote(model):
                raise ValueError("Agent 只支持 Ollama、API 或 CLI 模型")
            self.tag = ollama.model_tag(model)
            caps = set(ollama.model_capabilities(self.tag)) if self.agent_mode else set()
            if self.agent_mode:
                if "tools" not in caps or not caps.intersection({"completion", "chat"}):
                    raise ValueError("这个 Ollama 模型不支持工具调用")
            elif not ollama.is_chat_model(self.tag):
                raise ValueError("这个 Ollama 模型不支持对话")
            self.vision = "vision" in caps
            self.backend, self.label = "ollama", model
        self.thinking = agent._thinking_level(body.get("thinking"), self.thinking_info)

    def bind_model(self, *, search=None, stream=True):
        self.responses = openai_responses.Turn(search) if openai_models.responses(self.api, self.tag) else None
        self.use_stream = stream and self.backend != "cli"
        options = {"model": self.tag, "cancel": self.cancel, "emit": self.progress}
        if self.backend == "cli":
            source = "QQ" if self.qq_turn else "Agent" if self.agent_mode else "对话"
            self.chat_model = CliChatModel(**options, poll=self.poll, thinking=self.requested_thinking,
                                           source=source)
        elif self.api:
            self.chat_model = ApiChatModel(**options, api=self.api, responses_turn=self.responses,
                                           retry_connect=self.agent_mode)
        else:
            self.chat_model = OllamaChatModel(**options)

    def settings(self, budget=None, *, body=None):
        if self.backend == "cli":
            return {}
        body = body or {}
        options = {k: body[k] for k in ("temperature", "top_p") if body.get(k) is not None}
        if self.api:
            if body.get("max_completion_tokens") is not None:
                options["max_completion_tokens"] = body["max_completion_tokens"]
            elif body.get("max_tokens") is not None:
                options["max_tokens"] = body["max_tokens"]
            elif agent.openai_send_output_budget(self.api, self.tag):
                options["max_tokens"] = budget or agent.openai_output_budget(self.api, self.tag)
            if self.configure_thinking:
                options.update(agent.openai_thinking_payload(self.thinking_info, self.thinking, api=self.api))
        else:
            if budget:
                options["max_tokens"] = budget
            for key in ("max_tokens", "max_completion_tokens"):
                if body.get(key) is not None:
                    options[key] = body[key]
            if self.configure_thinking:
                options.update(agent.ollama_thinking_payload(ollama.model_thinking(self.tag), self.thinking))
        if self.window:
            self.window.cap_output(options)
        return options

    def wrap_model_call(self, request, handler):
        # None 只回到准备/预算节点，不重播上批工具。首个可见事件或参数分片之后禁止重试。
        try:
            result = handler(request)
        except StreamInterrupted as exc:
            if not self.agent_mode or self.visible or self.stream_retries >= 5 or self.cancelled():
                raise
            self.stream_retries += 1
            self.emit("retry", {"attempt": self.stream_retries, "max_retries": 5, "delay_ms": 0,
                                "code": "TRANSPORT", "error": str(exc)[:300]})
            return None
        except (RuntimeError, ValueError) as exc:
            error = getattr(exc, "body", exc)
            if not self.visible and not self.cancelled() and self._recover(error):
                return None
            if isinstance(exc, ChatStreamError):
                raise RuntimeError(f"API 返回错误：{str(error)[:500]}") from exc
            raise
        self.stream_retries = 0
        self.overflow_retried = False
        return result

    def after_model(self, state, runtime):
        message = state["messages"][-1]
        if self.qq_turn and self.model.partition("/")[0] == "cli:codex":
            self.qq_turn.add_codex_usage(message.response_metadata.get("reasoning_tokens"))
        usage = agent._usage_from_obj(message.response_metadata)
        self.on_reply(message, usage)
