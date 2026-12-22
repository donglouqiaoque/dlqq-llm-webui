# -*- coding: utf-8 -*-
"""
从零训练一个字符级 GPT
=======================

LangGraph 按准备数据、创建模型、续训、评估、区间训练、存档和采样组织执行。
training_data.py 负责字符表和切词缓存，training_engine.py 负责计算与 Trainer 存档。

数据量再大，内存也只跟 block_size / batch_size 有关，不跟语料大小有关。

用法（在工程根目录执行；内部调试用）：
    python code\\train.py --config properties\\chat_demo.properties
    python code\\train.py data_path=res\\chat_demo         # 必须指定语料目录

吃一整份大语料（txt 或 jsonl 都行，第一次运行会先花些时间切词，之后自动复用 cache）：
    python code\\train.py data_path=res\\my_corpus out_path=model\\firefly ^
        max_vocab=8000 n_layer=8 n_head=8 n_embd=512 block_size=256 batch_size=32 max_iters=60000

jsonl 里会自动找问答字段（input/target、Q/A、question/answer、src/tgt …），
也可以用 q_field= 和 a_field= 显式指定。切词缓存放 cache_dir 下的 training 子目录。
"""
from dataclasses import dataclass
from functools import lru_cache
import os
import sys
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langsmith import tracing_context

if os.path.dirname(os.path.abspath(__file__)) not in sys.path:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common


ROOT = common.find_root()
# ==================================================================
# 配置（properties 覆盖；内部调试时可用 key=value 覆盖）
# ==================================================================
CONFIG = dict(
    data_path   = None,      # None = 未配置，训练会直接报错；填语料目录，如 res/chat_demo
    block_size  = 128,       # 上下文长度（一次能看多少个字）
    n_layer     = 4,         # 层数
    n_head      = 4,         # 注意力头数
    n_embd      = 128,       # 隐藏维度（决定宽度）
    dropout     = 0.1,       # 随机丢弃比例，数据少时调大一点防过拟合
    batch_size  = 32,        # 每步并行多少段（显存不够就调小）
    max_iters   = 2000,      # 训练步数
    eval_interval = 200,     # 每多少步跑一次验证
    eval_iters  = 50,        # 每次验证抽多少批算平均 loss
    lr          = 3e-4,      # 初始学习率
    weight_decay= 0.1,       # AdamW 的权重衰减（只加在 2 维以上参数上）
    grad_clip   = 1.0,       # 梯度裁剪阈值，防止偶发梯度爆炸
    seed        = 1337,      # 随机种子，固定后结果可复现
    out_path    = "model/mymodel",      # 标准 HF 模型目录；配置里的 model= 会覆盖它
    # ---- 大语料相关 ----
    max_vocab   = 8000,      # 词表上限：只保留最常出现的前 N 个字符
    val_frac    = 0.05,      # 从语料尾部切这个比例做验证集
    cache_dir   = ".cache",          # 切词缓存根目录，每组保存到 training/<指纹>/
    prompt      = "",        # 训练结束采样用的开头；留空则自动挑
    # ---- 语料格式 ----
    data_format = "auto",    # auto / txt / jsonl；auto 按扩展名和文件开头判断
    q_field     = "",        # jsonl 里「问」的字段名；留空自动推断
    a_field     = "",        # jsonl 里「答」的字段名；留空自动推断
    chat_mode   = True,      # 语料是「用户：…／助手：…」问答格式；纯续写模型（诗词）设 False
    # ---- 对话参数（存进模型文件，chat.py / http_server 按模型取用）----
    chat_temperature = 0.8,  # 采样温度：越大越发散，越小越保守
    chat_top_k       = 40,   # 只从概率最高的 K 个里采样；0 = 不截断
    chat_max_new     = 180,  # 一次最多生成多少字
    # ---- 训练调度（长训练必需）----
    grad_accum      = 1,        # 梯度累积步数：显存不够时用它凑等效 batch
    warmup_iters    = 0,        # 学习率线性预热多少步
    lr_decay        = "cosine", # cosine = 余弦退火到 min_lr_frac；none = 恒定
    min_lr_frac     = 0.1,      # 退火终点 = lr * 这个比例
    grad_checkpoint = False,    # 梯度检查点：省显存，慢约 20-30%
    resume          = False,    # True = 从 out_path 续训（要有 iter；优化器状态可选）
    save_every      = 0,        # 每 N 步强制存一次盘（0 = 只在验证变好时存）
    keep_best_checkpoints = 1,  # 保留最近 N 个“验证变好”的 checkpoint；0 = 不保留，-1 = 不限制
    keep_forced_checkpoints = 1, # 保留最近 N 个强制保存的 checkpoint；0 = 不保留，-1 = 不限制
    save_dtype      = "fp32",   # fp32 / fp16 / bf16 —— 只影响权重文件
)

# ------------------------------------------------------------------
# 命令行：--config 读 properties；key=value 覆盖单项；--check-config 只校验不训练
# ------------------------------------------------------------------


def _parse_argv(argv):
    """解析内部调试参数。

    WebUI 启动训练时只会传 --config / --parent-pid；key=value 覆盖是给开发者
    临时改参数用的，不属于面向用户的入口。
    """
    cfg_file, parent_pid, check_only = None, 0, False   # 配置文件 / 父进程号 / 只检查不训练
    overrides = []                                      # key=value 形式的临时覆盖
    i = 0
    while i < len(argv):
        a = argv[i]                                     # 当前参数
        if a in ("--config", "-c") and i + 1 < len(argv):
            i += 1                                      # 跳过参数名，取下一个作为值
            cfg_file = argv[i]
        elif a.startswith("--config="):                 # 支持 --config=xxx 写法
            cfg_file = a.split("=", 1)[1]
        elif a == "--check-config":                     # 只打印关键配置，不开始训练
            check_only = True
        elif a == "--parent-pid" and i + 1 < len(argv):
            i += 1
            try:
                parent_pid = int(argv[i])               # WebUI 传父进程号，用于看门狗
            except ValueError:
                parent_pid = 0                          # 格式不对就当没传
        elif a.startswith("--parent-pid="):             # 支持 --parent-pid=1234
            try:
                parent_pid = int(a.split("=", 1)[1])
            except ValueError:
                parent_pid = 0
        elif a in ("-h", "--help"):                     # 打印模块说明后退出
            print(__doc__)
            sys.exit(0)
        elif "=" in a and not a.startswith("-"):        # 形如 max_iters=500 的覆盖项
            overrides.append(tuple(a.split("=", 1)))
        else:                                           # 不认识的参数直接报错，避免拼错后静默跑错
            print(f"[用法] 不认识的参数：{a}")
            sys.exit(2)
        i += 1
    return cfg_file, parent_pid, check_only, overrides



def load_settings(argv):
    cfg_file, parent_pid, check_only, overrides = _parse_argv(argv)
    config = CONFIG.copy()
    print(f"[环境] 解释器：{sys.executable}", flush=True)
    if cfg_file:
        path = common.resolve_path(ROOT, cfg_file)
        props = common.load_properties(path)
        if not props:
            raise ValueError(f"配置文件为空或读不到：{path}")
        ignored = common.apply_properties(config, props, root=ROOT)
        print(f"[配置] 已加载 {os.path.basename(path)}"
              + (f"（忽略 {', '.join(sorted(ignored))}）" if ignored else ""))
    for key, value in overrides:
        if key not in config:
            print(f"[警告] 未知配置项 {key}，忽略")
            continue
        try:
            config[key] = common.coerce_like(value, config[key])
        except (TypeError, ValueError):
            print(f"[警告] 配置项 {key}={value!r} 类型不对，忽略")
            continue
        print(f"[覆盖] {key} = {config[key]}")
    if config["eval_interval"] <= 0 or config["max_iters"] < 0 or config["save_every"] < 0:
        raise ValueError("eval_interval 必须为正数，max_iters 和 save_every 不能为负数")
    return config, parent_pid, check_only


@dataclass(frozen=True)
class TrainingJob:
    engine: object
    maximum: int
    interval: int
    save_every: int


class TrainingState(TypedDict, total=False):
    # step 始终指向下一次参数更新。图状态只含进度数字，不复制模型、梯度或语料。
    step: int
    best: float
    saved: bool
    metrics: dict[str, float]
    improved: bool


def _prepare(state: TrainingState, runtime: Runtime[TrainingJob]):
    runtime.context.engine.prepare()
    return {}


def _initialize(state: TrainingState, runtime: Runtime[TrainingJob]):
    runtime.context.engine.initialize()
    return {}


def _resume(state: TrainingState, runtime: Runtime[TrainingJob]):
    step, best, saved = runtime.context.engine.resume()
    return {"step": step, "best": best, "saved": saved}


def _next(state: TrainingState, runtime: Runtime[TrainingJob]):
    if state["step"] > runtime.context.maximum:
        return "sample"
    return "evaluate" if state["step"] % runtime.context.interval == 0 else "train"


def _evaluate(state: TrainingState, runtime: Runtime[TrainingJob]):
    metrics = runtime.context.engine.evaluate()
    return {"metrics": metrics, "improved": metrics["val"] < state["best"]}


def _best(state: TrainingState, runtime: Runtime[TrainingJob]):
    best = state["metrics"]["val"]
    runtime.context.engine.save(state["step"], best, "best")
    return {"best": best, "saved": True}


def _report(state: TrainingState, runtime: Runtime[TrainingJob]):
    runtime.context.engine.report(state["step"], state["metrics"], state["improved"])
    return {}


def _train(state: TrainingState, runtime: Runtime[TrainingJob]):
    # 下次评估发生在对应步更新之前，定时存档发生在对应步更新之后。首步不做定时存档。
    job, start = runtime.context, state["step"]
    stop = min(job.maximum + 1, (start // job.interval + 1) * job.interval)
    if job.save_every:
        multiple = max(1, (start + job.save_every - 1) // job.save_every)
        stop = min(stop, multiple * job.save_every + 1)
    job.engine.train_block(start, stop)
    return {"step": stop}


def _after_block(state: TrainingState, runtime: Runtime[TrainingJob]):
    last, period = state["step"] - 1, runtime.context.save_every
    if period and last > 0 and last % period == 0:
        return "forced"
    return _next(state, runtime)


def _forced(state: TrainingState, runtime: Runtime[TrainingJob]):
    runtime.context.engine.save(state["step"], state["best"], "forced")
    return {}


def _sample(state: TrainingState, runtime: Runtime[TrainingJob]):
    runtime.context.engine.sample(state["best"])
    return {}


def _final(state: TrainingState, runtime: Runtime[TrainingJob]):
    runtime.context.engine.save(state["step"], state["best"], "best")
    return {"saved": True}


@lru_cache(maxsize=1)
def training_graph():
    graph = StateGraph(TrainingState, context_schema=TrainingJob)
    graph.add_sequence([("prepare", _prepare), ("initialize", _initialize), ("resume", _resume)])
    for name, node in (("evaluate", _evaluate), ("best", _best), ("report", _report),
                       ("train", _train), ("forced", _forced), ("sample", _sample), ("final", _final)):
        graph.add_node(name, node)
    graph.add_edge(START, "prepare")
    for name in ("resume", "forced"):
        graph.add_conditional_edges(name, _next, ["evaluate", "train", "sample"])
    graph.add_conditional_edges("evaluate", lambda s: "best" if s["improved"] else "report", ["best", "report"])
    graph.add_edge("best", "report")
    graph.add_edge("report", "train")
    graph.add_conditional_edges("train", _after_block, ["evaluate", "train", "forced", "sample"])
    graph.add_conditional_edges("sample", lambda s: END if s["saved"] else "final", [END, "final"])
    graph.add_edge("final", END)
    return graph.compile(name="dlqq_training", checkpointer=False)


def run_training(engine, config):
    job = TrainingJob(engine, config["max_iters"], config["eval_interval"], config["save_every"])
    # 每次评估最多需要四步，定时存档最多增加两步。续训位置由 HF checkpoint 唯一决定。
    limit = 16 + 4 * (job.maximum // job.interval + 1)
    if job.save_every:
        limit += 2 * (job.maximum // job.save_every)
    with tracing_context(enabled=False):
        return training_graph().invoke({"step": 0}, context=job, config={"recursion_limit": limit})


def main(argv):
    common.setup_stdio()
    try:
        config, parent_pid, check_only = load_settings(argv)
    except ValueError as exc:
        print(f"[错误] {exc}")
        return 1
    if check_only:
        training_graph()
        print("[配置] 关键参数：")
        for key in ("data_path", "out_path", "n_layer", "n_head", "n_embd", "block_size",
                    "batch_size", "max_iters", "max_vocab", "val_frac", "resume", "cache_dir"):
            print(f"        {key} = {config[key]}")
        return 0
    if parent_pid:
        common.start_parent_watchdog(parent_pid)
    try:
        from training_engine import TrainingEngine
    except ImportError as exc:
        print(f"[错误] 缺少训练依赖，请先在环境页安装：{exc}")
        return 1
    result = run_training(TrainingEngine(config), config)
    if result["saved"]:
        print(f"模型已保存到 {config['out_path']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
