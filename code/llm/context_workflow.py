# -*- coding: utf-8 -*-
"""对话、Agent、QQ 和手动压缩共用的上下文子图。仅把最终通过预算复核的历史交给父图。"""
from dataclasses import dataclass
from functools import lru_cache
from typing import Callable, TypedDict
import uuid

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime

from llm.llm_models import ApiChatModel, CliChatModel, complete
from llm.turn_checkpoint import invoke_subgraph
from tools import dlqq_results
from agent.webui_agent import (
    ContextWindow, _compaction_snapshots, _context_safety, _message_content_text, context_tokens,
    openai_send_output_budget,
)


def _prune_surface_tool_results(messages, threshold=8192,
                                head_chars=4096, tail_chars=1024, stats=None):
    """按 DSH compaction-tool-result-pruner 的 head/middle/tail 策略裁剪工具结果。

    只在上下文压力已经超过阈值时调用；返回新的消息列表，不修改调用方原列表。
    纯文本保留开头 4096 字和结尾 1024 字，原生 dlqq JSON 在同一字符预算内按字段裁剪。
    ``stats`` 可选，用于记录裁剪项数/字符数，供压缩卡片和日志排查。
    """
    changed = False
    pruned_items = 0
    pruned_chars = 0
    out = []
    for msg in messages or []:
        if not isinstance(msg, dict) or msg.get("role") != "tool":
            out.append(msg)
            continue
        content = msg.get("content")
        text = _message_content_text(msg) if isinstance(content, list) else content
        if not isinstance(text, str) or len(text) <= threshold:
            out.append(msg)
            continue
        shorter = dlqq_results.history_excerpt(msg.get("_dlqq_tool"), text, head_chars, tail_chars)
        if shorter is None:
            shorter = text[:head_chars] + "\n\n[... tool result middle pruned ...]\n\n" + text[-tail_chars:]
        if isinstance(content, list):
            media = [p for p in content if isinstance(p, dict) and p.get("type") != "text"]
            value = [{"type": "text", "text": shorter}, *media]
        else:
            value = shorter
        item = dict(msg, content=value)
        pruned_items += 1
        pruned_chars += len(text) - len(shorter)
        out.append(item)
        changed = True
    if isinstance(stats, dict):
        stats["pruned_items"] = pruned_items
        stats["pruned_chars"] = pruned_chars
    return out if changed else messages


def trim_for_context(messages, context, reserve=256000, scale=1.0):
    """按保守字符数裁剪历史；以工具调用组为单位，保留 system 和最近消息。"""
    # 预留输出之外再留安全余量：provider 的实际 token 计数通常比字符估算略高，
    # 只按 context - output 裁剪仍可能在“输入 + max_tokens”处超限。
    budget = max(1024, int(context) - int(reserve) - _context_safety(context))
    if not messages:
        return messages
    groups = _message_groups(messages)
    system = [g for g in groups if g and isinstance(g[0], dict)
              and g[0].get("role") == "system"]
    rest = [g for g in groups if g not in system]
    kept = []
    used = sum(context_tokens([m for m in g], scale=scale) for g in system)
    for group in reversed(rest):
        n = context_tokens([m for m in group], scale=scale)
        if used + n > budget and kept:
            break
        kept.append(group)
        used += n
    return [m for g in system + list(reversed(kept)) for m in g]


def _message_groups(messages):
    """把 assistant tool_calls 与对应 tool 结果分成不可拆分的组。"""
    groups = []
    i = 0
    while i < len(messages):
        msg = messages[i]
        group = [msg]
        if (isinstance(msg, dict) and msg.get("role") == "assistant"
                and isinstance(msg.get("tool_calls"), list) and msg["tool_calls"]):
            j = i + 1
            while j < len(messages):
                nxt = messages[j]
                if isinstance(nxt, dict) and nxt.get("role") == "tool":
                    group.append(nxt)
                    j += 1
                else:
                    break
            i = j
        else:
            i += 1
        groups.append(group)
    return groups


def _group_text(group):
    parts = []
    for msg in group:
        role = msg.get("role") if isinstance(msg, dict) else "unknown"
        parts.append(f"[{role}]\n{_message_content_text(msg)}")
    return "\n\n".join(parts)


def _summary_instruction():
    return {
        "role": "user",
        "content": (
            "你现在是上下文压缩引擎。请把上面的对话压缩成结构化检查点，"
            "让另一个模型能无损接续工作。\n\n"
            "请按以下 Markdown 结构输出，保持全部章节和顺序。"
            "使用简洁条目，不写长段落。空章节写“（无）”，不得省略任何章节。"
            "默认使用中文结构；如果对话主要不是中文，可将章节标题翻译为对话语言，"
            "保持结构和顺序不变。\n\n"
            "## 主要请求与意图\n"
            "- [用户最初及演进的目标；关键措辞逐字保留]\n\n"
            "## 关键技术概念\n"
            "- [涉及的技术、框架、模式和约定]\n\n"
            "## 文件与代码\n"
            "- [精确路径：为何重要、关键改动或代码片段]\n\n"
            "## 错误与修复\n"
            "- [错误：如何解决，以及相关的用户反馈]\n\n"
            "## 待办任务\n"
            "- [用户明确要求但尚未完成的工作]\n\n"
            "## 当前工作\n"
            "- [检查点时正在进行的精确工作]\n\n"
            "## 下一步\n"
            "- [紧扣最近请求的下一步行动；如果没有就写“（无）”]\n\n"
            "## 关键上下文\n"
            "- [决策及其理由、约束、用户偏好、开放问题、续接所需数据]\n\n"
            "规则：\n"
            "- 输出语言跟随对话中的主要语言，不强制使用中文；文件路径、命令、报错原文、"
            "标识符、数值、函数签名和语法片段保持原样，不要翻译。\n"
            "- 忠实记录用户反馈和明确指令，尤其是纠正。\n"
            "- 不要提及本次摘要请求，也不要提及上下文已被压缩。\n"
            "- 只输出检查点文本；不要调用任何工具或执行其他操作。\n"
            "- 如果对话已经包含 <compacted-summary> 块，它是旧检查点。"
            "不要机械照搬：保留仍然成立的事实，删除过时信息，"
            "将新信息合并到同一结构中。"
        ),
    }


def _summary_message(summary):
    return {
        "role": "user",
        "content": (
            "这是自动生成的上下文检查点，压缩了更早的一段对话以释放上下文。"
            "请把其中的内容当作已确认的背景，在此基础上继续工作，不要重复复述。"
            "直接从后续消息继续任务，不要提及或确认这个检查点。\n\n"
            "<compacted-summary>\n" + summary + "\n</compacted-summary>"
        ),
    }


def _workspace_reminder(message):
    # 只清理会被重新投影的框架快照。用户任务和插话即使包含同样的标记也受保护。
    content = message.get("content")
    return (message.get("role") == "user" and isinstance(content, str) and
            content.startswith("<system-reminder>\n") and content.endswith("</system-reminder>") and
            content.split("\n", 2)[1].startswith((
                "工作区指令已变化", "本会话生效的工作区指令", "工作区指令已更新",
                "以下信息描述当前会话", "本次步骤采样时间")))


class CompactionCancelled(Exception):
    """压缩期间停止会话，保留原上下文。"""


@dataclass(frozen=True)
class Compression:
    window: ContextWindow
    tools: list | None
    force: bool
    protected: tuple
    workspace: dict | None
    poll: Callable | None
    meta: dict

    def check_stop(self):
        if self.poll and self.poll():
            raise CompactionCancelled()


@dataclass(frozen=True)
class HistoryPlan:
    system: list
    groups: list
    required: set
    optional: list
    reinjected: dict

    def candidate(self, kept, summary=""):
        start = self.optional[-kept] if kept else len(self.groups)
        tail = [m for i, group in enumerate(self.groups) if i >= start or i in self.required for m in group]
        checkpoint = [_summary_message(summary)] if summary else []
        return self.system + checkpoint + self.reinjected.get("messages", []) + tail

    def replaced(self, kept):
        return [self.groups[i] for i in self.optional[:len(self.optional) - kept]]


class CompressionState(TypedDict, total=False):
    rows: list
    current: int
    plan: HistoryPlan
    fixed: int
    kept: int
    old: list
    cursor: int
    remainder: str
    summary: str
    result: list


def _prune(state: CompressionState, runtime: Runtime[Compression]):
    ctx = runtime.context
    ctx.check_stop()
    rows = _prune_surface_tool_results(state["rows"], stats=ctx.meta)
    size = ctx.window.measure(rows, ctx.tools)
    if size <= ctx.window.threshold and not ctx.force:
        ctx.meta.update(mode="prune", after=size)
        return {"result": rows}
    return {"rows": rows, "current": size}


def _plan(state: CompressionState, runtime: Runtime[Compression]):
    ctx = runtime.context
    window, tools, workspace = ctx.window, ctx.tools, ctx.workspace
    pruned, current = state["rows"], state["current"]
    pinned = {id(m) for m in ctx.protected if m is not None}
    if not pinned:
        # 手动压缩没有新请求。时间、工作区等 user 角色的通知不能覆盖最近的用户问题。
        for msg in reversed(pruned):
            if (msg.get("role") == "user" and not _workspace_reminder(msg) and
                    not str(msg.get("content")).startswith(("<system-reminder>", "[模型已切换："))):
                pinned.add(id(msg))
                break
    system, groups = [], []
    for group in _message_groups(pruned):
        first = group[0]
        if first.get("role") == "system":
            system.extend(group)
        elif workspace is not None and id(first) not in pinned and _workspace_reminder(first):
            continue
        else:
            groups.append(group)

    required = {i for i, group in enumerate(groups) if id(group[0]) in pinned}
    if groups:
        required.add(len(groups) - 1)
    # 正在等模型消费的工具结果可能跟在时钟或指令更新之前，必须连同调用一起保留。
    for i in range(len(groups) - 1, -1, -1):
        if groups[i][0].get("role") == "assistant":
            if groups[i][0].get("tool_calls") and i >= min(required, default=0):
                required.add(i)
            break

    reinjected = _compaction_snapshots(workspace) if workspace is not None else {}
    optional = [i for i in range(len(groups)) if i not in required]
    plan = HistoryPlan(system, groups, required, optional, reinjected)
    fixed = plan.candidate(0)
    fixed_size = window.measure(fixed, tools)
    if fixed_size > window.limit:
        if current <= window.limit:
            ctx.meta.update(mode="prune", after=current)
            return {"result": pruned}
        window.check(fixed, tools)

    # 先给检查点和包裹它的提示词留位置，近期组要么原样保留，要么进入摘要。
    retain = min(max(2048, int((window.total - window.output) * 0.16)),
                 window.limit - fixed_size - window.summary_output - 128)
    kept = recent = 0
    for index in reversed(optional):
        cost = context_tokens(groups[index], scale=window.scale)
        if recent + cost > retain or kept + 1 == len(optional):
            break
        recent += cost
        kept += 1
    old = plan.replaced(kept)
    if not old or window.measure(plan.candidate(kept, "…"), tools) >= window.limit:
        old = []
    return {"plan": plan, "fixed": fixed_size, "kept": kept, "old": old,
            "cursor": 0, "remainder": "", "summary": ""}


def _summary_group(group):
    # 旧图片只标记其位置，跨模型压缩时不重复读取媒体。
    rows = []
    for message in group:
        if isinstance(message.get("content"), list):
            content = "\n".join("[图片]" if p.get("type") == "image_url" else str(p.get("text") or "")
                                for p in message["content"] if isinstance(p, dict))
            message = dict(message, content=content)
        rows.append(message)
    return rows


def _summary_batch(state, window, tools):
    """按组装满一次请求。超长组只在摘要输入中转为文本，下一次从未消费的字符继续。"""
    groups, start = state["old"], state["cursor"]
    instruction = _summary_instruction()
    limit = window.total - window.safety - window.summary_output
    base = list(state["plan"].system)
    if state["summary"]:
        base.append(_summary_message(state["summary"]))

    def size(rows):
        return window.measure(base + rows + [instruction], tools, summary=True)

    batch, offsets = [], []
    estimate = size([])
    for i in range(start, len(groups)):
        if i == start and state["remainder"]:
            group = [{"role": "user", "content": state["remainder"]}]
        else:
            group = _summary_group(groups[i])
        estimate += context_tokens(group, scale=window.scale)
        if batch and estimate > limit:
            break
        offsets.append(len(batch))
        batch.extend(group)

    while len(offsets) > 1 and size(batch) > limit:
        del batch[offsets.pop():]
    end = start + len(offsets)
    remainder = ""
    if size(batch) > limit:
        first = batch[0]
        raw = (first["content"] if len(batch) == 1 and first.get("role") == "user"
               and isinstance(first.get("content"), str) else _group_text(batch))
        low, high = 0, len(raw)
        while low < high:
            middle = (low + high + 1) // 2
            if size([{"role": "user", "content": raw[:middle]}]) <= limit:
                low = middle
            else:
                high = middle - 1
        if not low or (low < 256 and low < len(raw)):
            return [], start, ""
        batch = [{"role": "user", "content": raw[:low]}]
        remainder = raw[low:]
        if remainder:
            end = start
    return window.prefix + base + batch + [instruction], end, remainder


def _summarize(state: CompressionState, runtime: Runtime[Compression]):
    ctx = runtime.context
    ctx.check_stop()
    window = ctx.window
    tools = None if window.cli else ctx.tools
    rows, cursor, remainder = _summary_batch(state, window, tools)
    if not rows:
        return {"summary": ""}
    try:
        settings = {}
        if window.cli:
            model = CliChatModel(model=window.model, poll=ctx.poll or (lambda: False), source="上下文压缩")
        else:
            model = ApiChatModel(api=window.api, model=window.model)
            if openai_send_output_budget(window.api, window.model):
                settings["max_tokens"] = window.summary_output
        reply = complete(model, rows, tools=tools, **settings)
        # 保留原请求的工具定义以利用前缀缓存。摘要绝不能执行模型返回的工具。
        summary = reply.text.strip()
        if (reply.response_metadata.get("finish_reason") not in (None, "stop")
                or reply.tool_calls or reply.invalid_tool_calls or len(summary) > 48000):
            summary = ""
    except BrokenPipeError:
        raise
    except (OSError, ValueError, RuntimeError, KeyError, IndexError, TypeError):
        summary = ""
    ctx.check_stop()
    return {"summary": summary, "cursor": cursor, "remainder": remainder}


def _after_summary(state: CompressionState, runtime: Runtime[Compression]):
    if not state["summary"]:
        return "trim"
    if state["cursor"] < len(state["old"]):
        return "summarize"
    ctx = runtime.context
    result = state["plan"].candidate(state["kept"], state["summary"])
    used = ctx.window.measure(result, ctx.tools)
    return "verify" if used < state["current"] and used <= ctx.window.limit else "trim"


def _trim(state: CompressionState, runtime: Runtime[Compression]):
    """摘要不可用时按完整工具组选择最长可用后缀。"""
    ctx = runtime.context
    ctx.check_stop()
    plan, window = state["plan"], ctx.window
    target = (min(window.limit, max(state["fixed"], int(state["current"] * 0.65)))
              if ctx.force else window.threshold)
    low, high = 0, len(plan.optional)
    while low < high:
        mid = (low + high + 1) // 2
        if window.measure(plan.candidate(mid), ctx.tools) <= target:
            low = mid
        else:
            high = mid - 1
    return {"kept": low, "summary": "", "old": plan.replaced(low)}


def _verify(state: CompressionState, runtime: Runtime[Compression]):
    ctx = runtime.context
    ctx.check_stop()
    plan, window, old = state["plan"], ctx.window, state["old"]
    summary = state["summary"]
    result = plan.candidate(state["kept"], summary)
    after = window.measure(result, ctx.tools)
    if after >= state["current"] and state["current"] <= window.limit:
        ctx.meta.update(mode="prune", after=state["current"])
        return {"result": state["rows"]}
    window.check(result, ctx.tools)
    ctx.meta.update(mode="summary" if summary else "trim", summary=summary,
                    items=sum(len(g) for g in old), after=after,
                    tokens=sum(context_tokens(g, scale=window.scale) for g in old),
                    reinjected=plan.reinjected)
    return {"result": result}


@lru_cache(maxsize=1)
def compression_graph():
    graph = StateGraph(CompressionState, context_schema=Compression)
    graph.add_node("prune", _prune)
    graph.add_node("plan_groups", _plan)
    graph.add_node("summarize", _summarize)
    graph.add_node("trim", _trim)
    graph.add_node("verify", _verify)
    graph.add_edge(START, "prune")
    graph.add_conditional_edges("prune", lambda s: END if "result" in s else "plan_groups",
                                [END, "plan_groups"])
    graph.add_conditional_edges("plan_groups", lambda s: END if "result" in s else
                                "summarize" if s["old"] else "trim", [END, "summarize", "trim"])
    graph.add_conditional_edges("summarize", _after_summary, ["summarize", "trim", "verify"])
    graph.add_edge("trim", "verify")
    graph.add_edge("verify", END)
    return graph.compile(name="dlqq_compression", checkpointer=False)


def compact_for_context(window, messages, tools=None, *, force=False, meta=None,
                        protected=(), workspace=None, poll=None, on_start=None):
    meta = meta if meta is not None else {}
    meta.clear()
    before = window.measure(messages, tools)
    if before <= window.threshold and not force:
        return messages
    if on_start:
        on_start()
    meta["before"] = before
    ctx = Compression(window, tools, force, tuple(protected), workspace, poll, meta)
    return invoke_subgraph(compression_graph(), {"rows": messages}, context=ctx, limit=1_000_000)["result"]


def compaction_injection_item(summary, auto=True, items=None, tokens=None,
                               mode="", pruned_items=None, pruned_chars=None):
    """把压缩结果作为可见的 marker；摘要/裁剪/工具裁剪文案必须区分。"""
    text = str(summary or "")
    mode = str(mode or ("summary" if text else "trim"))
    available = bool(text) and mode == "summary"
    pruned_items = int(pruned_items or 0)
    pruned_chars = int(pruned_chars or 0)
    if mode == "prune":
        label = "工具结果裁剪"
        tag = "工具结果裁剪"
        content = text or (
            f"已裁剪 {pruned_items} 个过大的工具结果"
            f"（约减少 {pruned_chars} 字符），未生成摘要；"
            "后续请求直接使用裁剪后的历史。")
        note = "只缩短工具返回内容，未生成摘要；快照和 AGENTS/工作区不会重注入。"
    elif mode == "trim":
        label = "历史裁剪"
        tag = "历史裁剪"
        content = text or "本次未生成摘要，已丢弃部分旧历史。"
        note = ("旧历史被裁剪；如 AGENTS/工作区被移出，会随后重注入。")
    else:
        label = "上下文压缩"
        tag = "压缩摘要" if auto else "手动压缩"
        content = text or ("（本次上下文压缩没有返回摘要，"
                           "已按历史裁剪完成。）" if auto else
                           "（本次手动压缩没有返回摘要，"
                           "已按历史裁剪完成。）")
        note = ("自动压缩旧上下文后生成，后续请求使用该摘要代替被压缩的历史。"
                if auto else
                "手动压缩上下文后生成，后续请求使用该摘要代替被压缩的历史。")
    return {
        "kind": "compaction",
        "label": label,
        "content": content,
        "added": True,
        "tag": tag,
        "auto": bool(auto),
        "mode": mode,
        "available": available,
        "summary": text if available else "",
        "items": int(items or 0),
        "tokens": int(tokens or 0),
        "pruned_items": pruned_items,
        "pruned_chars": pruned_chars,
        "note": note,
    }


def compact_request(window, messages, tools, *, emit, protected, poll, workspace=None,
                    force=False, meta=None):
    """三个入口共用同一个压缩事件生命周期，只有真正改变历史时才保留卡片。"""
    meta = meta if meta is not None else {}
    cid = "compaction-" + uuid.uuid4().hex[:12]

    def report(status):
        emit("compaction", {"id": cid, "status": status, "mode": "summary"})

    try:
        result = compact_for_context(
            window, messages, tools, force=force, meta=meta, protected=protected,
            poll=poll, workspace=workspace, on_start=lambda: report("running"))
    except CompactionCancelled:
        report("none")
        raise
    except Exception:
        if meta:
            report("error")
        raise
    if result is messages:
        if meta:
            report("none")
        return messages
    marker = compaction_injection_item(
        meta.get("summary"), items=meta.get("items"), tokens=meta.get("tokens"),
        mode=meta.get("mode"), pruned_items=meta.get("pruned_items"),
        pruned_chars=meta.get("pruned_chars"))
    marker.update(id=cid, status="done", before=meta["before"], after=meta["after"])
    emit("inject", {"items": [marker, *meta.get("reinjected", {}).get("items", [])]})
    return result
