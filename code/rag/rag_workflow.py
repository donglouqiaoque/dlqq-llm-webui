# -*- coding: utf-8 -*-
"""RAGFlow 多查询检索图。图按请求隔离配置、模型和日志，不生成最终回答。"""
from dataclasses import dataclass
from functools import lru_cache
import re
import time
from typing import TypedDict

from langchain_core.documents import Document
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime

from llm.turn_checkpoint import invoke_subgraph
from providers import openai_client
from rag import ragflow_client
from rag.rag_prompts import RetrievalModel


def _auto_thinking_level(question):
    """按问题长度/分句数量粗略选择思考档位。

    短问题用 low，中等复杂度用 medium，长问题或多条件问题用 high；
    这只是自动档的启发式，用户仍可在工作流里固定档位。
    """
    text = re.sub(r"\s+", "", str(question or ""))
    marks = sum(text.count(x) for x in ("，", "；", "。", "？", "?", "！", "!",
                                        "\n"))
    size = len(text)
    if size <= 18 and marks <= 1:
        return "low"
    if size <= 60 and marks <= 4:
        return "medium"
    return "high"


def _classify_retrieval_route(question):
    """短问题走直搜，长问题、多条件或多问句允许改写。"""
    text = re.sub(r"\s+", "", str(question or ""))
    size = len(text)
    clauses = sum(text.count(x) for x in ("，", "；", "。", "？", "?",
                                          "！", "!", "\n"))
    markers = sum(text.count(x) for x in (
        "并且", "而且", "同时", "分别", "如果", "假如", "比较", "区别",
        "哪些", "如何", "怎么", "为什么", "能否", "是否同时"))
    if size > 30 or clauses >= 3 or markers >= 2:
        return "complex", f"长度 {size}、分句 {clauses}、复杂标记 {markers}"
    return "simple", f"长度 {size}、分句 {clauses}"


class RetrievalState(TypedDict, total=False):
    question: str
    route: str
    route_reason: str
    thinking: str
    rewritten_query: str
    query_variants: list[str]
    subqueries: list[str]
    dataset_ids: list[str]
    candidate_k: int
    attempt: int
    threshold: float
    best_similarity: float
    ranked: list[tuple[float, Document]]
    chunks: list[Document]
    grade: str
    fallback: bool
    result: dict


@dataclass
class Retrieval:
    cfg: dict
    options: dict
    name: str
    ids: list | None
    top_k: int
    trace: dict
    model: RetrievalModel | None = None

    def log(self, step, **fields):
        self.trace["steps"].append({"step": step, **fields})


def _classify(state: RetrievalState, runtime: Runtime[Retrieval]):
    job = runtime.context
    options = job.options
    question = state["question"]
    configured = options["thinking"]
    thinking = _auto_thinking_level(question) if configured == "auto" else configured
    job.log("thinking", configured=configured, effective=thinking)
    route, reason = _classify_retrieval_route(question)
    job.trace["route"] = route
    job.log("classify", route=route, reason=reason)
    rewrite = route == "complex" and options["rewrite"]
    if rewrite or options["decompose"] or options["rerank"]:
        job.model = RetrievalModel(job.name, thinking)
    if not rewrite:
        job.log("rewrite", status="skipped", reason="简单问题走直搜" if route == "simple" else "工作流已关闭改写")
    return {"route": route, "route_reason": reason, "thinking": thinking, "rewritten_query": "",
            "query_variants": [question] if not rewrite or options["original"] else []}


def _rewrite(state: RetrievalState, runtime: Runtime[Retrieval]):
    job = runtime.context
    started = time.monotonic()
    query = job.model.rewrite(state["question"])
    job.log("rewrite", status="ok", query=query, duration_ms=int((time.monotonic() - started) * 1000))
    return {"rewritten_query": query, "query_variants": list(dict.fromkeys([*state["query_variants"], query]))}


def _decompose(state: RetrievalState, runtime: Runtime[Retrieval]):
    job = runtime.context
    queries = []
    if job.options["decompose"]:
        started = time.monotonic()
        queries = job.model.decompose(state["question"], job.options["max_subqueries"])
        job.log("decompose", status="ok" if queries else "empty", queries=queries,
                duration_ms=int((time.monotonic() - started) * 1000))
    else:
        job.log("decompose", status="disabled")
    variants = list(dict.fromkeys([*state["query_variants"], *queries]))
    job.trace.update(query_variants=variants, subqueries=queries)
    ids = ragflow_client.retrieval_datasets(job.cfg, job.ids)
    candidate_k = min(20, max(job.top_k + 3, 8))
    job.log("queries", route=state["route"], variants=variants, dataset_ids=ids,
            top_k=job.top_k, candidate_k=candidate_k)
    return {"subqueries": queries, "query_variants": variants, "dataset_ids": ids, "candidate_k": candidate_k,
            "attempt": 1, "threshold": job.options["min_similarity"], "best_similarity": 0.0, "fallback": False}


def _chunk_key(chunk):
    return chunk.metadata.get("document"), chunk.metadata.get("dataset"), chunk.page_content


def _retrieve(state: RetrievalState, runtime: Runtime[Retrieval]):
    job = runtime.context
    found = {}
    best = state["best_similarity"]
    retriever = ragflow_client.RAGFlowRetriever(cfg=job.cfg, dataset_ids=state["dataset_ids"],
                                                 page_size=state["candidate_k"])
    for query in state["query_variants"]:
        started = time.monotonic()
        chunks = retriever.invoke(query)
        variant_best = 0.0
        for chunk in chunks:
            try:
                score = float(chunk.metadata.get("similarity") or 0)
            except (TypeError, ValueError):
                score = 0.0
            variant_best = max(variant_best, score)
            key = _chunk_key(chunk)
            if key not in found or score > found[key][0]:
                found[key] = (score, chunk)
        best = max(best, variant_best)
        job.log("retrieve", attempt=state["attempt"], query=query, count=len(chunks),
                best_similarity=round(variant_best, 4), duration_ms=int((time.monotonic() - started) * 1000))
    return {"ranked": sorted(found.values(), key=lambda pair: pair[0], reverse=True), "best_similarity": best}


def _grade(state: RetrievalState, runtime: Runtime[Retrieval]):
    job = runtime.context
    chunks = [chunk for score, chunk in state["ranked"] if score >= state["threshold"]][:state["candidate_k"]]
    best = round(state["best_similarity"], 4)
    job.log("similarity_filter", attempt=state["attempt"], min_similarity=state["threshold"],
            input=len(state["ranked"]), kept=len(chunks), best_similarity=best)
    status = "pass" if chunks else "fail" if state["attempt"] >= job.options["max_attempts"] else "retry"
    job.log("grade", attempt=state["attempt"], status=status, kept=len(chunks), best_similarity=best)
    return {"chunks": chunks, "grade": status}


def _adjust(state: RetrievalState, runtime: Runtime[Retrieval]):
    threshold = min(state["threshold"], max(0.05, round(state["threshold"] - 0.05, 2)))
    k = min(20, state["candidate_k"] + 3)
    attempt = state["attempt"] + 1
    runtime.context.log("adjust", next_attempt=attempt, min_similarity=threshold, candidate_k=k)
    return {"attempt": attempt, "threshold": threshold, "candidate_k": k}


def _fallback(state: RetrievalState, runtime: Runtime[Retrieval]):
    chunks = [chunk for _, chunk in state["ranked"][:runtime.context.top_k]]
    runtime.context.log("fallback", route="direct_raw", count=len(chunks), reason="重试达到上限，回退到原始相似度排序")
    return {"fallback": True, "chunks": chunks}


def _rerank(state: RetrievalState, runtime: Runtime[Retrieval]):
    job = runtime.context
    candidates = chunks = state["chunks"]
    rerank_fallback, error, selected_count = False, "", 0
    if not job.options["rerank"]:
        job.log("llm_rerank", status="disabled")
    elif state["fallback"] or not candidates:
        job.log("llm_rerank", status="skipped", reason="未达到阈值，保留原始召回")
    else:
        started = time.monotonic()
        try:
            selected, diag = job.model.review(state["question"], candidates)
            selected_count = len(selected)
            if selected:
                keys = {_chunk_key(chunk) for chunk in selected}
                chunks = selected + [chunk for chunk in candidates if _chunk_key(chunk) not in keys]
                status = "ok"
            elif job.options["rerank_fallback"]:
                rerank_fallback = True
                status = "fallback"
                diag["reason"] = "复核未选中任何片段，回退原始召回"
            else:
                status, chunks = "empty", []
                diag["reason"] = "复核未选中任何片段，严格模式返回空"
            job.log("llm_rerank", status=status, input=len(candidates), selected=selected_count, kept=len(chunks),
                    duration_ms=int((time.monotonic() - started) * 1000), **diag)
        except (openai_client.OpenAIError, RuntimeError, OSError, ValueError) as exc:
            error = str(exc)
            job.log("llm_rerank", status="error", error=error)
    chunks = chunks[:job.top_k]
    note = ""
    if rerank_fallback:
        note = "大模型复核未选中片段，已回退原始召回。结果可能需要人工判断"
    elif not chunks:
        note = "大模型复核后没有与本问题直接相关的片段" if candidates else "没有片段达到最低相似度"
    result = {k: state[k] for k in ("question", "route", "route_reason", "rewritten_query", "query_variants",
                                     "subqueries", "dataset_ids", "thinking", "fallback")}
    result.update(model=job.name, workflow=job.options, chunks=ragflow_client.as_chunks(chunks), count=len(chunks),
                  best_similarity=round(state["best_similarity"], 4), min_similarity=job.options["min_similarity"],
                  effective_min_similarity=state["threshold"], attempts=state["attempt"],
                  max_attempts=job.options["max_attempts"], low_confidence=state["fallback"] and bool(chunks),
                  llm_reranked=bool(job.options["rerank"] and not error and not state["fallback"]),
                  rerank_selected=selected_count, rerank_fallback=rerank_fallback, rerank_error=error, note=note)
    return {"result": result}


def _route(state: RetrievalState, runtime: Runtime[Retrieval]):
    return "rewrite" if state["route"] == "complex" and runtime.context.options["rewrite"] else "decompose"


@lru_cache(maxsize=1)
def retrieval_graph():
    graph = StateGraph(RetrievalState, context_schema=Retrieval)
    for name, node in (("classify", _classify), ("rewrite", _rewrite), ("decompose", _decompose),
                       ("retrieve", _retrieve), ("evaluate", _grade), ("adjust", _adjust),
                       ("raw", _fallback), ("rerank", _rerank)):
        graph.add_node(name, node)
    graph.add_edge(START, "classify")
    graph.add_conditional_edges("classify", _route, ["rewrite", "decompose"])
    graph.add_edge("rewrite", "decompose")
    graph.add_edge("decompose", "retrieve")
    graph.add_edge("retrieve", "evaluate")
    graph.add_conditional_edges("evaluate", lambda s: s["grade"], {"pass": "rerank", "fail": "raw", "retry": "adjust"})
    graph.add_edge("adjust", "retrieve")
    graph.add_edge("raw", "rerank")
    graph.add_edge("rerank", END)
    return graph.compile(name="dlqq_retrieval", checkpointer=False)


def llm_retrieve(question, dataset_ids=None, top_k=None, model=None, cfg=None, source="rag"):
    """检索测试和 Agent 工具共用同一张图。每个请求只写一条带完整步骤的本地日志。"""
    question = str(question or "").strip()
    trace = {"ts": time.time(), "source": source, "question": question, "steps": []}
    started = time.monotonic()
    try:
        if not question:
            raise ValueError("检索问题不能为空")
        config = ragflow_client.normalize_config(cfg or ragflow_client.load_config())
        workflow = trace["workflow"] = config["workflow"]
        top_k = ragflow_client.retrieval_limit(top_k, config["top_k"])
        name = str(model or config["llm_model"] or "").strip()
        job = Retrieval(config, workflow, name, dataset_ids, top_k, trace)
        result = invoke_subgraph(retrieval_graph(), {"question": question}, context=job)["result"]
        trace["result"] = {k: result[k] for k in (
            "count", "best_similarity", "model", "rewritten_query", "query_variants", "subqueries",
            "min_similarity", "route", "attempts", "fallback", "low_confidence", "rerank_fallback")}
        return result
    except Exception as exc:
        trace["error"] = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        trace["duration_ms"] = int((time.monotonic() - started) * 1000)
        try:
            ragflow_client.append_trace(trace)
        except (OSError, TypeError, ValueError):
            pass
