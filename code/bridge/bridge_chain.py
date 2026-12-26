# -*- coding: utf-8 -*-
"""透明代理使用 LangChain 流式链，保留调用方的完整工具协议，不在本地执行。"""
import base64
from contextlib import ExitStack, closing
from dataclasses import dataclass
import json
import struct

from langchain_core.embeddings import Embeddings
from langchain_core.runnables import RunnableGenerator, RunnableLambda
from langsmith import tracing_context

from providers import ollama_client as ollama, openai_client


class UpstreamError(RuntimeError):
    def __init__(self, message, status=502):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class Frame:
    """body=None 只发送流式响应头。原始字节送客户端，文本增量只供服务面板显示。"""
    status: int
    content_type: str
    stream: bool
    body: bytes | None
    text: str = ""
    reasoning: str = ""


def _payload(request, model, api):
    payload = dict(request, model=model, stream=bool(request.get("stream")))
    if not api:
        if "thinking" in payload:
            thinking = bool(payload.pop("thinking"))
            payload["think"] = thinking
            payload.setdefault("reasoning_effort", "medium" if thinking else "none")
    else:
        level = payload.pop("thinking", None)
        if level is not None:
            level = str(level).strip().lower()
            if level in ("", "off", "false", "0", "none", "no"):
                level = "none"
            elif level in ("true", "on", "yes", "1"):
                level = "medium"
            payload["reasoning_effort"] = level
    return payload


def _frame(status, ctype, stream, raw):
    data = raw.decode("utf-8", errors="replace").strip()
    if stream:
        data = data[5:].strip() if data.startswith("data:") else ""
    if 200 <= status < 300 and data and data != "[DONE]":
        try:
            obj = json.loads(data)
            if isinstance(obj, dict):
                return Frame(status, ctype, stream, raw, ollama.delta_text(obj), ollama.delta_reasoning(obj))
        except (ValueError, TypeError, KeyError, AttributeError, IndexError):
            pass  # 面板无法识别的扩展事件仍原样转发。
    return Frame(status, ctype, stream, raw)


def chat_frames(request, model, *, api=None, base=None):
    """连接由外层管理，客户端中途断开时即使生成器未耗尽也释放连接。"""
    def prepare(req):
        return _payload(req, model, api is not None)

    def forward(requests):
        for payload in requests:
            try:
                if api is not None:
                    conn, resp = openai_client.open_chat(api, payload, timeout=openai_client.chat_timeout(api))
                else:
                    conn, resp = ollama.open_chat(payload, base, timeout=600)
            except Exception as exc:
                name = "API" if api is not None else "Ollama"
                raise UpstreamError(f"无法连接 {name}：{type(exc).__name__}: {exc}") from exc
            resources.callback(conn.close)
            ctype = resp.getheader("Content-Type") or "application/json"
            if 200 <= resp.status < 300 and payload["stream"]:
                yield Frame(resp.status, "text/event-stream; charset=utf-8", True, None)
                for raw in resp:
                    yield _frame(resp.status, ctype, True, raw)
            else:
                yield _frame(resp.status, ctype, False, resp.read())

    chain = RunnableLambda(prepare) | RunnableGenerator(forward)
    with tracing_context(enabled=False), ExitStack() as resources, closing(chain.stream(request)) as frames:
        yield from frames


def _vector(row):
    value = row.get("embedding") if isinstance(row, dict) else None
    if isinstance(value, str):
        try:
            data = base64.b64decode(value, validate=True)
            return [item[0] for item in struct.iter_unpack("<f", data)]
        except (ValueError, struct.error):
            return []
    return value if isinstance(value, list) else []


class BridgeEmbeddings(Embeddings):
    """每个请求独立保留用量和响应。API 原文返回客户端，Ollama 向量由 HTTP 层编码。"""
    def __init__(self, model, *, api=None, base=None, options=None):
        self.model = model
        self.api, self.base = api, base
        self.options = options or {}
        self.body = b""
        self.tokens = 0
        self.status = 200

    def embed_query(self, text):
        return self._request(text if self.api is not None else [text])[0]

    def embed_documents(self, texts):
        return self._request(texts)

    def _request(self, inputs):
        payload = dict(self.options, model=self.model, input=inputs)
        provider = "API" if self.api is not None else "Ollama"
        try:
            if self.api is not None:
                conn, resp = openai_client.open_embeddings(self.api, payload, timeout=300)
            else:
                conn, resp = ollama.open_embed(payload, self.base)
        except Exception as exc:
            raise UpstreamError(f"无法连接 {provider}：{type(exc).__name__}: {exc}") from exc
        with closing(conn):
            self.status = resp.status
            self.body = resp.read()
        if not 200 <= self.status < 300:
            detail = self.body[:500].decode("utf-8", errors="replace")
            raise UpstreamError(f"{provider} embedding 失败：{detail}", self.status)
        try:
            data = json.loads(self.body)
            if not isinstance(data, dict):
                raise ValueError("需要 JSON 对象")
            if self.api is not None:
                rows = data.get("data")
                if not isinstance(rows, list) or not rows:
                    raise UpstreamError("API 没有返回 embedding")
                self.tokens = int((data.get("usage") or {}).get("prompt_tokens") or 0)
                return [_vector(row) for row in rows]
            vectors = data.get("embeddings")
            if not isinstance(vectors, list) or not vectors:
                raise UpstreamError("Ollama 没有返回 embedding")
            if len(vectors) != len(inputs):
                raise UpstreamError("Ollama 返回的向量数量与输入数量不一致")
            self.tokens = int(data.get("prompt_eval_count") or 0)
            return vectors
        except (TypeError, ValueError, AttributeError) as exc:
            raise UpstreamError(f"解析 {provider} embedding 响应失败：{exc}") from exc
