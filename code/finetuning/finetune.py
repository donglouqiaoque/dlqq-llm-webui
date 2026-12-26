# -*- coding: utf-8 -*-
r"""本地因果语言模型微调入口。

python code\finetuning\finetune.py --config properties\finetune\local_lora.properties --check-config
去掉 --check-config 后才读取本地底座和语料，运行独立的微调图。
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
from typing import TypedDict

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langsmith import tracing_context

from core import common
from finetuning.finetune_engine import FineTuneEngine
from finetuning.finetune_sources import Settings, parse_settings, preflight


class FineTuneState(TypedDict, total=False):
    epoch: int
    step: int
    output: str


def fingerprint(cfg: Settings) -> str:
    payload = json.dumps(cfg.model_dump(), sort_keys=True, allow_nan=False)
    return hashlib.sha256(payload.encode()).hexdigest()


def _initialize(state: FineTuneState, runtime: Runtime[FineTuneEngine]):
    runtime.context.initialize()
    return {"epoch": 0, "step": 0}


def _epoch(state: FineTuneState, runtime: Runtime[FineTuneEngine]):
    number = state["epoch"] + 1
    return {"epoch": number, "step": runtime.context.epoch(number, state["step"])}


def _next(state: FineTuneState, runtime: Runtime[FineTuneEngine]):
    cfg = runtime.context.cfg
    if state["epoch"] >= cfg.epochs or (cfg.max_steps and state["step"] >= cfg.max_steps):
        return "save"
    return "epoch"


def _save(state: FineTuneState, runtime: Runtime[FineTuneEngine]):
    return {"output": str(runtime.context.save(state["step"]))}


def finetune_graph():
    # 图中只放进度。模型、优化器和本地数据留在子进程的 runtime.context。
    graph = StateGraph(FineTuneState, context_schema=FineTuneEngine)
    graph.add_sequence([("initialize", _initialize), ("epoch", _epoch)])
    graph.add_node("save", _save)
    graph.add_edge(START, "initialize")
    graph.add_conditional_edges("epoch", _next, ["epoch", "save"])
    graph.add_edge("save", END)
    return graph.compile(name="dlqq_finetune", checkpointer=False)


def run_finetune(engine: FineTuneEngine):
    with tracing_context(enabled=False):
        return finetune_graph().invoke({"step": 0, "epoch": 0}, context=engine,
                                      config={"recursion_limit": engine.cfg.epochs + 8})


def main(argv=None):
    common.setup_stdio()
    parser = argparse.ArgumentParser(description="对本机 HF 或 Ollama 底座进行监督微调")
    parser.add_argument("--config", required=True)
    parser.add_argument("--parent-pid", type=int, default=0)
    parser.add_argument("--expected-config")
    parser.add_argument("--check-config", action="store_true")
    args = parser.parse_args(argv)
    root = common.find_root()
    try:
        if args.parent_pid:
            common.start_parent_watchdog(args.parent_pid)
        path = common.resolve_path(root, args.config)
        if not os.path.isfile(path):
            raise ValueError(f"配置文件不存在：{path}")
        cfg = parse_settings(common.load_properties(path))
        if args.expected_config and fingerprint(cfg) != args.expected_config:
            raise ValueError("启动期间微调配置已发生变化，请重新检查后启动")
        if args.check_config:
            finetune_graph()
            print(f"[配置] {cfg.source} · {cfg.method} · {cfg.export} · "
                  f"model/finetune/{cfg.output_name}（仅校验配置，未加载模型和语料）")
            return 0
        os.environ.update(HF_HUB_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1",
                          TRANSFORMERS_OFFLINE="1", USE_HUB_KERNELS="0")
        plan = preflight(root, cfg)
        if plan["missing"]:
            raise ValueError("请在环境页安装微调所需依赖：" + "、".join(plan["missing"]))
        result = run_finetune(FineTuneEngine(root, cfg, plan))
        print(f"[完成] 已微调 {result['step']} 步，保存至 {result['output']}", flush=True)
        return 0
    except (OSError, ValueError, RuntimeError, ImportError, TypeError, KeyError, MemoryError) as exc:
        print(f"[错误] 微调失败：{type(exc).__name__} {exc}", flush=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())
