# -*- coding: utf-8 -*-
r"""LangGraph 的单轮最新检查点。持久化只接受显式的恢复数据，不反序列化可执行任务。"""
from contextvars import Context
from threading import RLock
from uuid import uuid4

from langgraph.checkpoint.base import BaseCheckpointSaver, CheckpointTuple, empty_checkpoint
from langsmith import tracing_context


def invoke_subgraph(graph, inputs, *, context, limit=32):
    """压缩和检索由父轮次调用，但不继承其 thread、同步持久化模式或事件流。"""
    def run():
        with tracing_context(enabled=False):
            return graph.invoke(inputs, {"recursion_limit": limit}, context=context)

    # 只传递显式的模型、停止回调和业务上下文。子图失败不留下可恢复的半份摘要。
    return Context().run(run)


class TurnSaver(BaseCheckpointSaver):
    """每轮独立。仅保留最新一步，避免每次工具调用留下一份完整会话。"""
    def __init__(self, kind, sid, *, saved=None, persist=None):
        super().__init__()
        self.thread = f"{kind}:{sid or uuid4().hex}"
        self.config = {"configurable": {"thread_id": self.thread, "checkpoint_ns": ""}}
        self.persist = persist
        self.latest = None
        self.lock = RLock()
        if saved and isinstance(saved, dict):
            # 只恢复业务通道。进程中断后重新由 START 进入，决不能从文件恢复下一次工具调用。
            header = saved.get("graph") or {}
            if not isinstance(header, dict) or header.get("thread_id", self.thread) != self.thread:
                return
            previous = empty_checkpoint()
            previous["channel_values"] = {"recovery": {k: v for k, v in saved.items() if k != "graph"}}
            previous["channel_versions"] = {"recovery": 1}
            self.put(self.config, previous, {"source": "input", "step": -1, "parents": {}}, {})

    def recovery(self):
        checkpoint = self.get(self.config)
        return checkpoint["channel_values"].get("recovery") if checkpoint else None

    def get_tuple(self, config):
        with self.lock:
            key = config["configurable"]
            if (self.latest is None or key.get("thread_id") != self.thread or key.get("checkpoint_ns")
                    or key.get("checkpoint_id") not in (None, self.latest.checkpoint["id"])):
                return None
            return self.latest

    def list(self, config, *, filter=None, before=None, limit=None):
        item = self.get_tuple(config or self.config)
        if not item or limit == 0:
            return
        if before and item.checkpoint["id"] >= before["configurable"]["checkpoint_id"]:
            return
        if all(item.metadata.get(k) == v for k, v in (filter or {}).items()):
            yield item

    def put(self, config, checkpoint, metadata, new_versions):
        with self.lock:
            key = config["configurable"]
            if key["thread_id"] != self.thread or key.get("checkpoint_ns"):
                raise ValueError("工作流检查点不属于本次会话")
            values = checkpoint["channel_values"]
            recovery = values.get("recovery")
            if self.persist and "recovery" in new_versions and recovery:
                header = {"thread_id": self.thread, "checkpoint_id": checkpoint["id"],
                          "node": values.get("phase"), "step": values.get("step", 0),
                          "cursor": values.get("cursor", 0)}
                self.persist(recovery, header)
            config = {"configurable": {"thread_id": self.thread, "checkpoint_ns": "",
                                       "checkpoint_id": checkpoint["id"]}}
            self.latest = CheckpointTuple(config, checkpoint, metadata, pending_writes=[])
            return config

    def put_writes(self, config, writes, task_id, task_path=""):
        # 在同一轮中允许框架查询尚未提交的写入。只有整个超步成功后才落盘。
        with self.lock:
            item = self.get_tuple(config)
            if item:
                item.pending_writes.extend((task_id, channel, value) for channel, value in writes)

    def delete_thread(self, thread_id):
        if thread_id == self.thread:
            with self.lock:
                self.latest = None
