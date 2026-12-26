# -*- coding: utf-8 -*-
"""共用的 LangGraph 轮次图。模型通过 LangChain 消息调用，工具逐个执行和提交。"""
from contextlib import closing
from typing import Annotated, TypedDict

from langchain.agents.middleware import AgentMiddleware, ModelRequest, ModelResponse
from langchain_core.messages import BaseMessage, message_chunk_to_message
from langgraph.channels import UntrackedValue
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langsmith import tracing_context

from llm.llm_messages import ModelReply, TurnStopped, as_messages
from llm.llm_models import CharacterChatModel
from llm.llm_tools import ToolBatch
from llm.turn_checkpoint import TurnSaver


class TurnState(TypedDict, total=False):
    step: int
    cursor: int
    phase: str
    accepted: bool
    recovery: dict
    # 临时请求可能包含展开后的图片、供应商参数等，不能随检查点保存。
    messages: Annotated[list[BaseMessage], UntrackedValue(list)]
    settings: Annotated[dict, UntrackedValue(dict)]
    reply: Annotated[ModelReply | None, UntrackedValue(object)]
    batch: Annotated[tuple, UntrackedValue(tuple)]


class TurnMiddleware(AgentMiddleware):
    """一次执行持有一套上下文和工具。节点只通过标准模型/工具请求访问供应商。"""
    def __init__(self, receive):
        self.receive = receive
        self.writer = None
        self.synchronous = False
        self.use_stream = True
        self.saver = None
        self.visible = False

    def emit(self, event, data):
        # QQ 需要在 CLI 读下一条事件之前完成转发，前端由图的 custom 流在请求线程投递。
        if self.writer is None or self.synchronous:
            self.receive(event, data)
        if self.writer is not None:
            self.writer((event, data))

    def progress(self, event, data):
        if event not in ("retry", "keepalive"):
            self.visible = True
        self.emit(event, data)

    def cancelled(self):
        return False

    def snapshot(self):
        return None

    def execute(self, call):
        raise ValueError("本轮不支持工具调用")

    def unavailable(self, name):
        return f"工具不存在：{name}"

    def prepare(self):
        pass

    def before_model(self, state, runtime):
        self.visible = False
        rows, schemas, settings = self.build_request(state["step"])
        self.tools_for_step = ToolBatch(schemas, self.execute, self.progress, self.cancelled, self.unavailable)
        return {"messages": as_messages(rows), "settings": settings}

    def wrap_model_call(self, request, handler):
        return handler(request)

    def invoke_model(self, request):
        model = request.model
        if request.tools:
            model = model.bind_tools(request.tools)
        if self.use_stream:
            chunks = []
            for chunk in model.stream(request.messages, **request.model_settings):
                chunks.append(chunk)
                reason = chunk.additional_kwargs.get("reasoning_content")
                if reason:
                    self.progress("reasoning", {"text": reason})
                if chunk.text:
                    self.progress("token", {"text": chunk.text})
                for call in getattr(chunk, "tool_call_chunks", ()):
                    self.visible = True
                    if call.get("name"):
                        self.progress("tool_pending", {"name": call["name"], "index": call["index"]})
            if not chunks:
                raise ValueError("模型未返回消息")
            answer = message_chunk_to_message(chunks[0] + chunks[1:])
        else:
            answer = model.invoke(request.messages, **request.model_settings)
            meta = answer.response_metadata
            reason = answer.additional_kwargs.get("reasoning_content")
            if reason:
                self.progress("reasoning", {"text": reason})
            if answer.text and meta.get("sent_text") != answer.text:
                self.progress("token", {"text": answer.text})
            for index, call in enumerate(meta.get("provider_calls") or []):
                name = call["function"]["name"]
                index = call.get("index", index)
                if meta.get("sent_calls", {}).get(index) != name:
                    self.progress("tool_pending", {"index": index, "name": name})
        return ModelResponse(result=[answer])

    def after_tools(self):
        pass

    def accept(self, reply):
        return True


def _active(runtime: Runtime[TurnMiddleware]):
    turn = runtime.context
    turn.writer = runtime.stream_writer
    if turn.cancelled():
        raise TurnStopped()
    return turn


def _record(turn, phase, **updates):
    snapshot = turn.snapshot()
    if snapshot is not None:
        updates["recovery"] = snapshot
    return {"phase": phase, **updates}


def _prepare(state: TurnState, runtime: Runtime[TurnMiddleware]):
    turn = _active(runtime)
    turn.prepare()
    return _record(turn, "prepare", reply=None, batch=(), cursor=0)


def _budget(state: TurnState, runtime: Runtime[TurnMiddleware]):
    turn = _active(runtime)
    return _record(turn, "budget", **turn.before_model(state, runtime))


def _model(state: TurnState, runtime: Runtime[TurnMiddleware]):
    turn = _active(runtime)
    request = ModelRequest(model=turn.chat_model, messages=state["messages"], runtime=runtime, state=state,
                           tools=turn.tools_for_step.tools, model_settings=state["settings"])
    response = turn.wrap_model_call(request, turn.invoke_model)
    reply = ModelReply.from_message(response.result[-1]) if response else None
    if reply:
        turn.after_model({**state, "messages": [reply.message]}, runtime)
    return _record(turn, "model", messages=[], settings={}, reply=reply, batch=reply.requests() if reply else ())


def _route_model(state: TurnState):
    if state["reply"] is None:
        return "prepare"
    return "intent" if state["batch"] else "finish"


def _intent(state: TurnState, runtime: Runtime[TurnMiddleware]):
    turn = _active(runtime)
    turn.record_intent(state["reply"].assistant())
    return _record(turn, "intent", cursor=0)


def _tool(state: TurnState, runtime: Runtime[TurnMiddleware]):
    turn = _active(runtime)
    cursor = state["cursor"]
    result = turn.tools_for_step.run_one(state["batch"][cursor])
    # 即使执行中收到停止，也先保存已完成的副作用，再由下个节点检查停止。
    turn.record_result(result)
    return _record(turn, "tool", cursor=cursor + 1)


def _after_tools(state: TurnState, runtime: Runtime[TurnMiddleware]):
    turn = _active(runtime)
    turn.after_tools()
    return _record(turn, "after_tools", step=state["step"] + 1)


def _finish(state: TurnState, runtime: Runtime[TurnMiddleware]):
    turn = _active(runtime)
    accepted = turn.accept(state["reply"])
    return _record(turn, "finish", accepted=accepted, step=state["step"] + 1)


def turn_graph(saver):
    graph = StateGraph(TurnState, context_schema=TurnMiddleware)
    graph.add_node("prepare", _prepare)
    graph.add_node("budget", _budget)
    graph.add_node("model", _model)
    graph.add_node("intent", _intent)
    graph.add_node("tool", _tool)
    graph.add_node("after_tools", _after_tools)
    graph.add_node("finish", _finish)
    graph.add_edge(START, "prepare")
    graph.add_edge("prepare", "budget")
    graph.add_edge("budget", "model")
    graph.add_conditional_edges("model", _route_model, ["prepare", "intent", "finish"])
    graph.add_edge("intent", "tool")
    graph.add_conditional_edges("tool", lambda s: "tool" if s["cursor"] < len(s["batch"])
                                else "after_tools", ["tool", "after_tools"])
    graph.add_edge("after_tools", "prepare")
    graph.add_conditional_edges("finish", lambda s: END if s["accepted"] else "prepare",
                                [END, "prepare"])
    return graph.compile(name="dlqq_turn", checkpointer=saver)


def _turn_events(turn):
    saver = turn.saver or TurnSaver("adhoc", "")
    config = {**saver.config, "recursion_limit": 1_000_000}
    graph = turn_graph(saver)
    result = None
    # sync 让意图和每个工具结果的提交完成后才执行下一节点。断线不会导致工具自动重跑。
    with tracing_context(enabled=False):
        events = graph.stream({"step": 0, "cursor": 0, "accepted": False}, config, context=turn,
                              stream_mode=["custom", "values"], durability="sync", version="v1")
        try:
            with closing(events):
                for mode, data in events:
                    if mode == "custom" and not turn.synchronous:
                        yield data
                    elif mode == "values":
                        result = data
        finally:
            turn.writer = None
    if not result or not result.get("accepted"):
        raise RuntimeError("工作流结束时未收到完整回答")
    yield None, result["reply"]


def run_turn(turn):
    with closing(_turn_events(turn)) as events:
        for event, data in events:
            if event is None:
                return data
            try:
                turn.receive(event, data)
            except OSError:
                # 普通对话接收端已断开，先通知生成线程退出，再等待图流关闭。
                # Agent 在 SSE 层单独处理页面断线，后台执行不会进入这里。
                turn.chat_model.cancel.set()
                raise


class CharacterTurn(TurnMiddleware):
    """字符级推理没有工具。工作进程保持模型常驻，每轮只接收调用者构造的文本。"""
    def __init__(self, model, sample, text, options):
        super().__init__(None)
        self.chat_model = CharacterChatModel(model=model, sample=sample)
        self.text, self.options = text, options

    def build_request(self, step):
        return [{"role": "user", "content": self.text}], [], self.options

    def cancelled(self):
        return self.chat_model.cancel.is_set()


def character_stream(model, sample, text, *, on_reasoning=None, **options):
    turn = CharacterTurn(model, sample, text, options)
    with closing(_turn_events(turn)) as events:
        try:
            for event, data in events:
                if event == "token":
                    yield data["text"]
                elif event == "reasoning" and on_reasoning is not None:
                    on_reasoning(data["text"])
        finally:
            turn.chat_model.cancel.set()
