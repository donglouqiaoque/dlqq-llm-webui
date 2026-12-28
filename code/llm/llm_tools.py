# -*- coding: utf-8 -*-
"""按请求绑定授权工具。模型只收到公开 JSON Schema，运行时信息留在闭包中。"""
from dataclasses import dataclass
from functools import partial

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.tools import StructuredTool
from langgraph.prebuilt import ToolNode

from llm.llm_messages import ToolRequest, TurnStopped
from tools import dlqq_results, mcp_client


class SchemaTool(StructuredTool):
    """MCP 参数名由服务端决定，config、run_manager、self 等也可以是合法业务字段。"""
    def _to_args_and_kwargs(self, tool_input, tool_call_id):
        # 整个参数对象作为位置参数传入，隔离 LangChain 自己的回调和运行配置。
        return (tool_call_id, self._parse_input(tool_input, tool_call_id)), {}


def schema_tool(schema, invoke):
    fn = schema["function"]
    return SchemaTool(name=fn["name"], description=fn.get("description") or "",
                      args_schema=fn.get("parameters") or {"type": "object", "properties": {}},
                      metadata={"provider_schema": schema}, func=invoke)


@dataclass(frozen=True)
class MCPResult:
    raw: object
    text: str
    failed: bool
    structured: dict | None = None

    def message(self, call, limit=None):
        """模型只收到 content；完整结果经 ToolMessage.artifact 交给时间线。"""
        text = self.text
        if limit and len(text) > limit:
            text = dlqq_results.web_excerpt(self.structured, limit) if self.structured else text[:limit]
        message = call.result(text, self.failed)
        if self.structured is not None:
            message.artifact = {"dlqq_result": self.structured}
        else:
            message.artifact = self.text
        return message


def mcp_result(client, name, arguments, meta):
    """MCP 的原始名称、客户端和工作区来自运行时绑定，模型只能提供 arguments。"""
    raw = client.call_tool(name, arguments, meta=meta)
    if dlqq_results.describe(client, name):
        structured = dlqq_results.envelope(raw, name)
        if structured is not None:
            return MCPResult(raw, dlqq_results.compact(structured), not structured["success"], structured)
    return MCPResult(raw, mcp_client.tool_result_text(raw), isinstance(raw, dict) and bool(raw.get("isError")))


def model_tool_row(result):
    """模型历史仅额外标记已验证的结构化结果，供压缩使用。wire_messages 不发送该标记。"""
    row = {"role": "tool", "tool_call_id": result.tool_call_id, "content": result.content}
    if isinstance(result.artifact, dict) and "dlqq_result" in result.artifact:
        row["_dlqq_tool"] = result.artifact["dlqq_result"]["tool"]
    return row


class ToolBatch(AgentMiddleware):
    """冻结本步真实提供的定义。搜索命中的工具要到下一次模型请求时才能调用。"""
    def __init__(self, schemas, execute, emit, cancelled, unavailable=None):
        self.execute = execute
        self.emit = emit
        self.cancelled = cancelled
        self.unavailable = unavailable or (lambda name: f"工具不存在：{name}")
        self.calls = {}
        self.tools = [schema_tool(schema, partial(self._execute, schema["function"]["name"]))
                      for schema in schemas]
        self.node = None

    def _execute(self, name, uid, args):
        call = self.calls[uid]
        if name != call.name or args != call.args:
            raise ValueError("工具参数和已确认的调用不一致")
        return self.execute(ToolRequest(uid, name, args, call.index))

    def wrap_tool_call(self, request, handler):
        if self.cancelled():
            raise TurnStopped()
        call = self.calls[request.tool_call["id"]]
        self.emit("tool", {"name": call.name, "arguments": call.args, "index": call.index})
        if call.error:
            result = call.result(call.error, True)
        elif request.tool is None:
            result = call.result(self.unavailable(call.name), True)
        else:
            result = handler(request)
        if not isinstance(result, ToolMessage) or result.tool_call_id != call.id:
            raise ValueError("工具结果与调用 ID 不匹配")
        data = {"name": call.name, "index": call.index, "is_error": result.status == "error"}
        if isinstance(result.artifact, dict) and "dlqq_result" in result.artifact:
            data.update(text="", dlqq_result=result.artifact["dlqq_result"])
        else:
            data["text"] = result.artifact if isinstance(result.artifact, str) else result.text
            if isinstance(result.artifact, dict) and result.artifact.get("image_preview"):
                data["image_preview"] = result.artifact["image_preview"]
        self.emit("tool_result", data)
        return result

    def run_one(self, call):
        # 每次只向 ToolNode 交一个工具，避免并行副作用，结果持久化后才允许下一次调用。
        if self.node is None:
            self.node = ToolNode(self.tools, handle_tool_errors=False, wrap_tool_call=self.wrap_tool_call)
        self.calls[call.id] = call
        message = AIMessage(content="", tool_calls=[{"id": call.id, "name": call.name, "args": call.args}])
        try:
            output = self.node.invoke({"messages": [message]})
            result, = output["messages"]
            return result
        finally:
            self.calls.pop(call.id, None)
