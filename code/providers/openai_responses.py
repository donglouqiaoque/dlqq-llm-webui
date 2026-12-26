# -*- coding: utf-8 -*-
"""WebUI 内部 Chat 消息与 OpenAI Responses API 的适配。"""
import json

from providers import openai_models


class Turn:
    """仅在一次生成的工具循环内重放原始输出，不把加密推理项写入跨供应商会话。"""
    def __init__(self, search=None):
        self.search = search
        self.outputs = {}

    def remember(self, items):
        ids = tuple(x["call_id"] for x in items if x["type"] in
                    ("function_call", "tool_search_call"))
        if ids:
            self.outputs[ids] = [x for x in items if x["type"] in
                                 ("message", "function_call", "tool_search_call") or
                                 (x["type"] == "reasoning" and x.get("encrypted_content"))]


def _content(value):
    if not isinstance(value, list):
        return str(value or "")
    parts = []
    for block in value:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "image_url":
            image = block.get("image_url")
            if isinstance(image, str):
                image = {"url": image}
            if isinstance(image, dict) and image.get("url"):
                parts.append({"type": "input_image", "image_url": image["url"],
                              "detail": image.get("detail") or "auto"})
        elif block.get("text"):
            parts.append({"type": "input_text", "text": str(block["text"])})
    return parts or ""


def _inputs(messages, turn):
    items = []
    searches = {}
    for msg in messages:
        role = msg.get("role")
        content = _content(msg.get("content"))
        if role == "tool":
            cid = msg.get("tool_call_id")
            if cid in searches:
                items.append(searches[cid])
            else:
                items.append({"type": "function_call_output", "call_id": cid, "output": content})
            continue
        calls = msg.get("tool_calls") or []
        ids = tuple(c.get("id") for c in calls)
        if ids and turn and ids in turn.outputs:
            for item in turn.outputs[ids]:
                items.append(item)
                if item["type"] == "tool_search_call":
                    cid = item["call_id"]
                    searches[cid] = {"type": "tool_search_output", "execution": "client",
                                     "status": "completed", "call_id": cid, "tools": []}
            continue
        if content or not calls:
            items.append({"role": role, "content": content})
        for call in calls:
            fn = call["function"]
            args = fn.get("arguments") or "{}"
            items.append({"type": "function_call", "call_id": call["id"], "name": fn["name"],
                          "arguments": args if isinstance(args, str) else json.dumps(args)})
    return items, searches


def request(payload, turn=None):
    model = payload["model"]
    items, searches = _inputs(payload["messages"], turn)
    out = {"model": model, "input": items, "store": False, "stream": bool(payload.get("stream"))}
    for key in ("max_output_tokens", "max_completion_tokens", "max_tokens"):
        if payload.get(key) is not None:
            out["max_output_tokens"] = payload[key]
            break
    effort = payload.get("reasoning_effort")
    if effort:
        out["reasoning"] = {"effort": effort}
    if effort == "none":
        for key in ("temperature", "top_p"):
            if key in payload:
                out[key] = payload[key]
    search = turn.search if turn and openai_models.native_search(model) else None
    tools = []
    for tool in payload.get("tools") or []:
        fn = tool["function"]
        name = fn["name"]
        if search and search.catalog and name == "tool_search":
            tools.append({"type": "tool_search", "execution": "client",
                          "description": fn["description"], "parameters": fn["parameters"]})
            continue
        # MCP schema 中的可选参数必须保持可选，不能被自动转换成必填。
        definition = {"type": "function", "strict": False, **fn}
        cid = search.loaded.get(name) if search else None
        if cid and cid in searches:
            searches[cid]["tools"].append({**definition, "defer_loading": True})
        else:
            # 压缩移除早期检索记录后，保留当前仍需使用的定义。
            tools.append(definition)
    if tools:
        out["tools"] = tools
    return out


def _call(item):
    args = item.get("arguments", {})
    return {"type": "function", "id": item["call_id"],
            "function": {"name": "tool_search" if item["type"] == "tool_search_call" else item["name"],
                         "arguments": args if isinstance(args, str) else json.dumps(args, ensure_ascii=False)}}


def _text(item):
    return "".join(p.get("text") or p.get("refusal") or "" for p in item.get("content") or []
                   if p.get("type") in ("output_text", "refusal"))


def _usage(data):
    raw = data.get("usage")
    if not raw:
        return None
    return {"prompt_tokens": raw.get("input_tokens"),
            "prompt_tokens_details": raw.get("input_tokens_details") or {},
            "completion_tokens": raw.get("output_tokens")}


def _error(data):
    error = data.get("error")
    if error:
        if isinstance(error, dict) and error.get("code") == "context_length_exceeded":
            return "context_length_exceeded " + str(error.get("message") or "")
        return str(error.get("message") or error) if isinstance(error, dict) else str(error)
    if data.get("status") in ("failed", "cancelled"):
        return "OpenAI 响应未完成：" + data["status"]
    if data.get("status") == "incomplete":
        return "OpenAI 响应被截断：" + str((data.get("incomplete_details") or {}).get("reason") or "未知原因")
    return ""


def completion(data, turn=None):
    error = _error(data)
    if error:
        raise ValueError(error)
    items = data.get("output") or []
    if turn:
        turn.remember(items)
    message = {"role": "assistant",
               "content": "".join(_text(x) for x in items if x["type"] == "message")}
    calls = [_call(x) for x in items if x["type"] in ("function_call", "tool_search_call")]
    if calls:
        message["tool_calls"] = calls
    return {"choices": [{"message": message, "finish_reason": "tool_calls" if calls else "stop"}],
            "usage": _usage(data)}


def _chunk(delta):
    return {"choices": [{"delta": delta}]}


def events(stream, turn=None):
    """按输出项索引合并增量，收到完成事件后才允许执行工具。"""
    sent_text = {}
    pending = {}
    finished = {}

    def remaining_text(index, item):
        text = _text(item)
        sent = "".join(sent_text.get(index, []))
        if text.startswith(sent) and len(text) > len(sent):
            sent_text[index] = [text]
            return text[len(sent):]
        return ""

    for event in stream:
        kind = event.get("type")
        index = event.get("output_index", 0)
        if kind in ("response.output_text.delta", "response.refusal.delta"):
            piece = event.get("delta") or ""
            sent_text.setdefault(index, []).append(piece)
            yield _chunk({"content": piece})
        elif kind == "response.reasoning_summary_text.delta":
            yield _chunk({"reasoning_content": event.get("delta") or ""})
        elif kind in ("response.output_item.added", "response.output_item.done"):
            item = event.get("item") or {}
            if kind == "response.output_item.done":
                finished[index] = item
                if item.get("type") == "message":
                    tail = remaining_text(index, item)
                    if tail:
                        yield _chunk({"content": tail})
            if (item.get("type") in ("function_call", "tool_search_call") and
                    (item["type"] == "tool_search_call" or item.get("name")) and
                    item.get("call_id") and index not in pending):
                # 先让时间线显示调用中。完整参数只从最终确认的调用中发送一次。
                call = _call(item)
                call["function"]["arguments"] = ""
                pending[index] = (call["id"], item["type"], item.get("name"))
                yield _chunk({"tool_calls": [{**call, "index": index}]})
        elif kind in ("error", "response.failed", "response.incomplete", "response.cancelled"):
            data = event.get("response") or event
            detail = _error(data) or event.get("message") or "OpenAI 响应未完成"
            if event.get("code") == "context_length_exceeded":
                detail = "context_length_exceeded " + detail
            yield {"error": detail}
            return
        elif kind == "response.completed":
            data = event["response"]
            if _error(data):
                yield {"error": _error(data)}
                return
            items = data.get("output")
            if items is None:
                items = [finished[i] for i in sorted(finished)]
            calls = {i: item.get("call_id") for i, item in enumerate(items)
                     if item["type"] in ("function_call", "tool_search_call")}
            if (any(calls.get(i) != cid or items[i]["type"] != typ or
                    (typ == "function_call" and items[i].get("name") != name)
                    for i, (cid, typ, name) in pending.items()) or
                    len(set(calls.values())) != len(calls) or any(
                        not cid or items[i].get("status") not in (None, "completed") or
                        (items[i]["type"] == "function_call" and not items[i].get("name"))
                        for i, cid in calls.items())):
                yield {"error": "OpenAI 工具调用不完整或重复，已阻止执行"}
                return
            if turn:
                turn.remember(items)
            for i, item in enumerate(items):
                if item["type"] == "message":
                    tail = remaining_text(i, item)
                    if tail:
                        yield _chunk({"content": tail})
                elif i in calls:
                    yield _chunk({"tool_calls": [{**_call(item), "index": i}]})
            finish = "tool_calls" if calls else "stop"
            yield {"choices": [{"delta": {}, "finish_reason": finish}], "usage": _usage(data)}
            return
    raise OSError("OpenAI 响应流提前结束，未收到 response.completed")
