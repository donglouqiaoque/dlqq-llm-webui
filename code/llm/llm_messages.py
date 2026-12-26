# -*- coding: utf-8 -*-
r"""会话文件与供应商使用原始 JSON，模型和工具边界使用 LangChain 消息。"""
from dataclasses import dataclass
import json
import uuid

from langchain_core.messages import AIMessage, BaseMessage, ChatMessage, HumanMessage, SystemMessage, ToolMessage
from pydantic import FiniteFloat, TypeAdapter, ValidationError


type _JSONValue = None | str | bool | int | FiniteFloat | list[_JSONValue] | dict[str, _JSONValue]
_ARGUMENTS = TypeAdapter(dict[str, _JSONValue])


@dataclass(frozen=True)
class ToolRequest:
    id: str
    name: str
    args: dict
    index: int
    error: str = ""

    def result(self, content, failed=False):
        return ToolMessage(content=content, tool_call_id=self.id, name=self.name,
                           status="error" if failed else "success")


@dataclass(frozen=True)
class ModelReply:
    """LangChain 负责结构化消息。另存供应商原始参数字符串和下标，避免重编码改变前缀。"""
    message: AIMessage
    wire_calls: tuple[dict, ...]
    indexes: tuple[int, ...]

    @classmethod
    def parse(cls, text="", reasoning="", calls=()):
        valid, invalid, wire, indexes = [], [], [], []
        seen = set()
        for pos, call in enumerate(calls or ()):
            if not isinstance(call, dict) or not isinstance(call.get("function"), dict):
                raise ValueError("模型返回的工具调用结构无效，未执行该批工具。")
            fn = call.get("function") or {}
            name = str(fn.get("name") or "")
            uid = str(call.get("id") or f"call_{uuid.uuid4().hex}")
            if uid in seen:
                raise ValueError(f"同一批工具调用的 ID 重复，已停止执行：{uid}")
            seen.add(uid)
            raw = fn.get("arguments", "{}")
            if not isinstance(raw, str):
                raw = json.dumps(raw, ensure_ascii=False, allow_nan=False)
            try:
                args = _ARGUMENTS.validate_json(raw, strict=True)
            except ValidationError:
                invalid.append({"id": uid, "name": name, "args": raw,
                                "error": "工具参数必须是完整的 JSON 对象，未执行。"})
            else:
                valid.append({"id": uid, "name": name, "args": args})
            wire.append({"id": uid, "type": "function",
                         "function": {"name": name, "arguments": raw}})
            indexes.append(int(call["index"]) if call.get("index") is not None else pos)
        extra = {"reasoning_content": reasoning} if reasoning else {}
        msg = AIMessage(content=text or "", additional_kwargs=extra,
                        tool_calls=valid, invalid_tool_calls=invalid)
        return cls(msg, tuple(wire), tuple(indexes))

    @classmethod
    def from_message(cls, message):
        # LangChain 可以解析未闭合的流式 JSON。执行前必须重新校验最后收到的原文。
        calls = message.response_metadata.get("provider_calls")
        if calls is None:
            calls = _wire_calls(message)
        reply = cls.parse(message.text, message.additional_kwargs.get("reasoning_content"), calls)
        reply.message.response_metadata.update(message.response_metadata)
        reply.message.usage_metadata = message.usage_metadata
        return reply

    @property
    def text(self):
        return self.message.content

    @property
    def reasoning(self):
        return self.message.additional_kwargs.get("reasoning_content", "")

    def assistant(self):
        row = {"role": "assistant", "content": self.text}
        if self.reasoning:
            row["reasoning_content"] = self.reasoning
        if self.wire_calls:
            row["tool_calls"] = list(self.wire_calls)
        return row

    def requests(self):
        # 无效调用也要在原位置返回一个错误结果，不能用空字典代替参数执行。
        by_id = {c["id"]: c for c in self.message.tool_calls + self.message.invalid_tool_calls}
        result = []
        for call, index in zip(self.wire_calls, self.indexes, strict=True):
            item = by_id[call["id"]]
            error = item.get("error", "")
            result.append(ToolRequest(item["id"], item["name"], {} if error else item["args"],
                                      index, error))
        return tuple(result)


class TurnStopped(Exception):
    """停止时交还会话层，按原有规则修复未完成的调用并保存时间线。"""


def _wire_calls(message):
    if "tool_calls" in message.additional_kwargs:
        return message.additional_kwargs["tool_calls"]
    return [{"id": c.get("id"), "type": "function",
             "function": {"name": c.get("name"), "arguments":
                          c["args"] if isinstance(c.get("args"), str)
                          else json.dumps(c.get("args") or {}, ensure_ascii=False, allow_nan=False)}}
            for c in message.tool_calls + message.invalid_tool_calls]


def as_messages(rows):
    """保留原始参数空格、工具顺序、空 content、图片和特殊角色，避免改变缓存前缀。"""
    result = []
    for row in rows:
        if isinstance(row, BaseMessage):
            result.append(row)
            continue
        role = row["role"]
        content = row.get("content")
        fields = {"content": content if content is not None else ""}
        if row.get("name"):
            fields["name"] = str(row["name"])
        extra = {k: v for k, v in row.items() if k not in ("role", "content", "name", "tool_call_id")}
        if content is None:
            fields["response_metadata"] = {"null_content": True}
        fields["additional_kwargs"] = extra
        if role == "user":
            message = HumanMessage(**fields)
        elif role == "system":
            message = SystemMessage(**fields)
        elif role == "assistant":
            message = AIMessage(**fields)
        elif role == "tool":
            message = ToolMessage(tool_call_id=str(row.get("tool_call_id") or ""), **fields)
        else:
            message = ChatMessage(role=role, **fields)
        result.append(message)
    return result


def wire_messages(messages):
    """只映射模型协议字段，避免把 LangChain 自动生成的追踪 ID 和内部状态传给供应商。"""
    rows = []
    for message in messages:
        if isinstance(message, ChatMessage):
            role = message.role
        else:
            role = {"human": "user", "ai": "assistant", "system": "system", "tool": "tool"}[message.type]
        row = {"role": role, "content": None if message.response_metadata.get("null_content") else message.content}
        if message.name:
            row["name"] = message.name
        if isinstance(message, ToolMessage):
            row["tool_call_id"] = message.tool_call_id
        if isinstance(message, AIMessage):
            if "reasoning_content" in message.additional_kwargs:
                row["reasoning_content"] = message.additional_kwargs["reasoning_content"]
            calls = _wire_calls(message)
            if calls or "tool_calls" in message.additional_kwargs:
                row["tool_calls"] = calls
        rows.append(row)
    return rows
