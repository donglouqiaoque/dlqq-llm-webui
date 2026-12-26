# -*- coding: utf-8 -*-
"""同一组 LangChain 聊天模型服务于对话、Agent、QQ、标题、摘要、检索和桥接。"""
from collections.abc import Callable
import json
import re
from threading import Event

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, message_chunk_to_message
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult
from langchain_core.utils.function_calling import convert_to_openai_tool
from langsmith import tracing_context
from pydantic import Field
from tenacity import Retrying, retry_if_exception, stop_after_attempt, wait_exponential_jitter

import cli_client
from llm_messages import ModelReply, TurnStopped, as_messages, wire_messages
import ollama_client as ollama
import openai_client
import openai_models
import openai_responses


class StreamInterrupted(OSError):
    """已连接的供应商在响应流结束前断开。"""


class ChatStreamError(RuntimeError):
    def __init__(self, status, body):
        super().__init__(f"HTTP {status}: {str(body or '')[:300]}")
        self.status = status
        self.body = body or ""


def _open_chat_stream(api, payload, timeout, turn=None):
    """请求流式 usage；代理不支持 stream_options 时自动去掉重试一次。"""
    if openai_models.responses(api, payload["model"]):
        return openai_client.open_webui_chat(api, payload, timeout=timeout, turn=turn)
    data = dict(payload)
    want_usage = not openai_client.is_ollama_api(api)
    if want_usage:
        data["stream_options"] = {"include_usage": True}
    conn, resp = openai_client.open_chat(api, data, timeout=timeout)
    if want_usage and resp.status == 400:
        try:
            raw = resp.read().decode("utf-8", errors="replace")
        finally:
            conn.close()
        low = raw.lower()
        if "stream_options" in low or "include_usage" in low:
            data.pop("stream_options", None)
            conn, resp = openai_client.open_chat(api, data, timeout=timeout)
            return conn, resp
        raise ChatStreamError(resp.status, raw)
    return conn, resp


def _model_events(api, model, resp, turn=None, require_end=False):
    if openai_models.responses(api, model):
        return openai_responses.events(ollama.iter_sse(resp), turn)
    return ollama.iter_sse(resp, require_end=require_end)


def _is_context_overflow_text(text):
    low = str(text or "").lower()
    # 不要把输出参数错误或 tokens/minute 限流当成历史超窗。
    return any(x in low for x in (
        "context_length_exceeded", "context_window_exceeded", "maximum context length",
        "context window exceeded", "contextwindowexceeded", "context length exceeded",
        "context window is full", "ran out of room in the model's context window",
        "too many input tokens", "input is too long", "prompt is too long", "input too long",
        "超出上下文", "超过上下文", "上下文长度超限",
    )) or bool(re.search(r"(?:exceed\w*|too (?:large|long)|does not fit).{0,90}context (?:window|length)", low))


def _retryable(exc):
    if isinstance(exc, ChatStreamError):
        return (exc.status == 429 or exc.status >= 500) and not _is_context_overflow_text(exc.body)
    return isinstance(exc, OSError)


def _open_api(api, request, turn, cancel, emit):
    """Tenacity 只负责建连。读取流、上下文压缩和执行工具均在重试范围外。"""
    def pause(seconds):
        if cancel.wait(seconds):
            raise TurnStopped()

    def notice(state):
        exc = state.outcome.exception()
        status = getattr(exc, "status", 0)
        emit("retry", {"attempt": state.attempt_number, "max_retries": 5,
                       "delay_ms": int(state.next_action.sleep * 1000),
                       "code": "RATE_LIMIT" if status == 429 else "SERVER" if status else "TRANSPORT",
                       "error": str(getattr(exc, "body", "") or exc)[:300]})

    def connect():
        if cancel.is_set():
            raise TurnStopped()
        conn, resp = _open_chat_stream(api, request, timeout=openai_client.chat_timeout(api), turn=turn)
        if 200 <= resp.status < 300:
            return conn, resp
        try:
            raise ChatStreamError(resp.status, resp.read().decode("utf-8", errors="replace"))
        finally:
            conn.close()

    return Retrying(retry=retry_if_exception(_retryable), stop=stop_after_attempt(6),
                    wait=wait_exponential_jitter(multiplier=0.5, max=10, jitter=0.2),
                    before_sleep=notice, sleep=pause, reraise=True)(connect)


def _usage_metadata(usage):
    if not usage:
        return None
    inputs = usage.get("prompt_tokens", usage.get("input_tokens"))
    outputs = usage.get("completion_tokens", usage.get("output_tokens"))
    if type(inputs) is not int or type(outputs) is not int:
        return None
    return {"input_tokens": inputs, "output_tokens": outputs, "total_tokens": inputs + outputs}


def _result(message, usage=None, finish="stop", **meta):
    if finish == "length":
        raise ValueError("输出达到上限，未执行可能被截断的工具调用")
    calls = message.get("tool_calls") or []
    if calls and finish not in (None, "tool_calls", "stop", "function_call"):
        raise ValueError("模型没有确认工具调用完成，未执行该批工具。")
    reply = ModelReply.parse(message.get("content"), message.get("reasoning_content"), calls)
    reply.message.response_metadata.update(finish_reason=finish, usage=usage, provider_calls=calls, **meta)
    reply.message.usage_metadata = _usage_metadata(usage)
    return ChatResult(generations=[ChatGeneration(message=reply.message)])


def _delta_chunks(events, budget, cancel):
    """工具参数可跨多个分块。保留原始下标，直到收到完整结束信号才提交整组。"""
    finish = ""
    usage, parts, slots = None, [], {}
    for obj in events:
        if cancel.is_set():
            raise TurnStopped("".join(parts))
        usage = obj.get("usage") or usage
        error = obj.get("error")
        if error:
            if isinstance(error, dict):
                error = f"{error.get('code') or ''} {error.get('message') or error}".strip()
            raise ChatStreamError(400, str(error))
        choices = obj.get("choices")
        if not choices:
            continue
        choice = choices[0] or {}
        finish = choice.get("finish_reason") or finish
        delta = choice.get("delta") or choice.get("message") or {}
        reason, text = ollama.delta_reasoning(obj), ollama.delta_text(obj)
        if text:
            parts.append(text)
        chunks = []
        for pos, tc in enumerate(delta.get("tool_calls") or []):
            index = int(tc["index"]) if tc.get("index") is not None else pos
            slot = slots.setdefault(index, {"index": index, "id": "",
                                            "function": {"name": "", "arguments": []}})
            fn, current = tc.get("function") or {}, slot["function"]
            uid, name = tc.get("id"), fn.get("name")
            if (uid and slot["id"] and uid != slot["id"]) or (name and current["name"] and name != current["name"]):
                raise ValueError("同一工具下标对应了多次调用，已停止执行")
            args = fn.get("arguments", "")
            if not isinstance(args, str):
                args = json.dumps(args, ensure_ascii=False, allow_nan=False) if args is not None else ""
            chunks.append({"index": index, "id": uid if not slot["id"] else None,
                           "name": name if not current["name"] else None, "args": args})
            current["arguments"].append(args)
            if uid:
                slot["id"] = uid
            if name:
                current["name"] = name
        if reason or text or chunks:
            extra = {"reasoning_content": reason} if reason else {}
            yield ChatGenerationChunk(message=AIMessageChunk(
                content=text, additional_kwargs=extra, tool_call_chunks=chunks))
    if cancel.is_set():
        raise TurnStopped("".join(parts))
    if finish == "length":
        raise ValueError(f"模型输出达到单轮 max_tokens={budget} 的上限，回答或工具参数可能被截断。"
                         "请减少工具数量，或让模型把内容拆成多次创建/追加。")
    if slots and finish not in ("tool_calls", "stop", "function_call"):
        raise ValueError("模型没有确认工具调用完成，未执行该批工具。")
    calls = [slots[index] for index in sorted(slots)]
    for call in calls:
        fn = call["function"]
        fn["arguments"] = "".join(fn["arguments"])
    yield ChatGenerationChunk(message=AIMessageChunk(
        content="", chunk_position="last", usage_metadata=_usage_metadata(usage),
        response_metadata={"finish_reason": finish or "stop", "usage": usage, "provider_calls": calls}))


def _ignore(*args):
    return False


class ProviderModel(BaseChatModel):
    """配置和回调只活在本次请求。模型参数、工具和内容通过 LangChain 的标准入口传入。"""
    model: str
    cancel: Event = Field(default_factory=Event, exclude=True, repr=False)
    emit: Callable | None = Field(default=None, exclude=True, repr=False)
    cache: bool = False
    output_version: str = "v0"

    @property
    def _llm_type(self):
        return type(self).__name__

    @property
    def _identifying_params(self):
        return {"model": self.model}

    def bind_tools(self, tools, *, tool_choice=None, **kwargs):
        # 原始定义还用于上下文估算和工具搜索，不能改写字段、属性顺序或增加默认值。
        schemas = []
        for tool in tools:
            original = (getattr(tool, "metadata", None) or {}).get("provider_schema")
            schemas.append(original or convert_to_openai_tool(tool))
        if tool_choice is not None:
            kwargs["tool_choice"] = tool_choice
        return self.bind(tools=schemas, **kwargs)


class HttpChatModel(ProviderModel):
    timeout: float = 600

    def _open(self, messages, stream, stop, options):
        if self.cancel.is_set():
            raise TurnStopped()
        payload = dict(options, model=self.model, messages=wire_messages(messages), stream=stream)
        if stop:
            payload["stop"] = stop
        conn, resp = self._connect(payload)
        if not 200 <= resp.status < 300:
            try:
                raise ChatStreamError(resp.status, resp.read().decode("utf-8", errors="replace"))
            finally:
                conn.close()
        return conn, resp

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        conn, resp = self._open(messages, False, stop, kwargs)
        try:
            data = self._completion(resp.read().decode("utf-8", errors="replace"))
        finally:
            conn.close()
        choices = data.get("choices") or []
        if not choices:
            raise ValueError("模型没有返回 choices")
        choice = choices[0]
        return _result(choice.get("message") or {}, data.get("usage"), choice.get("finish_reason"))

    def _stream(self, messages, stop=None, run_manager=None, **kwargs):
        conn, resp = self._open(messages, True, stop, kwargs)
        try:
            budget = kwargs.get("max_completion_tokens", kwargs.get("max_tokens", "默认值"))
            yield from _delta_chunks(self._events(resp), budget, self.cancel)
        except OSError as exc:
            raise StreamInterrupted(str(exc)) from exc
        finally:
            conn.close()


class OllamaChatModel(HttpChatModel):
    def _connect(self, payload):
        return ollama.open_chat(payload, timeout=self.timeout)

    def _events(self, response):
        return ollama.iter_sse(response, require_end=True)

    def _completion(self, raw):
        return json.loads(raw)


class ApiChatModel(HttpChatModel):
    api: dict = Field(exclude=True, repr=False)
    responses_turn: object | None = Field(default=None, exclude=True, repr=False)
    retry_connect: bool = False

    def _connect(self, payload):
        timeout = min(self.timeout, openai_client.chat_timeout(self.api))
        if payload["stream"]:
            if self.retry_connect:
                return _open_api(self.api, payload, self.responses_turn, self.cancel, self.emit or _ignore)
            return _open_chat_stream(self.api, payload, timeout, self.responses_turn)
        return openai_client.open_webui_chat(self.api, payload, timeout=timeout, turn=self.responses_turn)

    def _events(self, response):
        return _model_events(self.api, self.model, response, self.responses_turn, require_end=True)

    def _completion(self, raw):
        return openai_client.webui_completion(self.api, self.model, raw, self.responses_turn)


class CliChatModel(ProviderModel):
    """JSONL 进度走同步回调，最终文件单独生成 AIMessage。后台摘要与标题不订阅进度。"""
    source: str
    poll: Callable = Field(default=_ignore, exclude=True, repr=False)
    thinking: str | None = None

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        if self.cancel.is_set():
            raise TurnStopped()
        response = cli_client.reply(self.model, wire_messages(messages), kwargs.get("tools", []),
                                    self.poll, self.thinking, source=self.source, on_event=self.emit)
        if self.cancel.is_set():
            raise TurnStopped()
        if not response:
            raise RuntimeError("CLI 未返回可用的模型消息")
        return _result(response, response.get("usage"), "tool_calls" if response.get("tool_calls") else "stop",
                       reasoning_tokens=response.get("_reasoning_tokens"),
                       sent_text=response.get("_sent_text"), sent_calls=response.get("_sent_calls") or {})


class CharacterChatModel(ProviderModel):
    """词表、采样与子进程生命周期归字符级模型所有，统一暴露增量与整条消息。"""
    sample: Callable = Field(exclude=True, repr=False)

    def _stream(self, messages, stop=None, run_manager=None, **kwargs):
        for piece in self.sample(messages[-1].text, **kwargs):
            if self.cancel.is_set():
                raise TurnStopped()
            if piece:
                chunk = piece if isinstance(piece, AIMessageChunk) else AIMessageChunk(content=piece)
                yield ChatGenerationChunk(message=chunk)
        yield ChatGenerationChunk(message=AIMessageChunk(content="", chunk_position="last",
                                                         response_metadata={"finish_reason": "stop"}))

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        chunks = [chunk.message for chunk in self._stream(messages, stop, **kwargs)]
        message = message_chunk_to_message(chunks[0] + chunks[1:])
        return ChatResult(generations=[ChatGeneration(message=message)])


def complete(model, rows, *, tools=(), **options):
    """标题、摘要和桥接请求也遵循相同的消息协议及本地跟踪策略。"""
    with tracing_context(enabled=False):
        bound = model.bind_tools(tools) if tools else model
        return bound.invoke(as_messages(rows), **options)
