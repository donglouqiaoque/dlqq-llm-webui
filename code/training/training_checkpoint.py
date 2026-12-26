# -*- coding: utf-8 -*-
"""从零训练的目录与断点约束。只用同一轮训练的完整状态恢复，不从推理权重启动。"""
import hashlib
import json
import math
from pathlib import Path
import re
import shutil

from core.cache_layout import safe_child

ORIGIN = "dlqq-scratch-v3"
STATE = "trainer_state.json"
WEIGHTS = "model.safetensors"
FILES = (STATE, WEIGHTS, "config.json", "chars.json", "meta.json", "optimizer.pt", "scheduler.pt", "rng_state.pth")
# 可延长训练、调整评估间隔、保存策略或推理配置。验证抽样、优化器、训练分布和架构保持一致。
FIXED = ("out_path", "block_size", "n_layer", "n_head", "n_embd", "dropout", "seed", "eval_iters",
         "batch_size", "grad_accum", "lr", "weight_decay", "grad_clip", "warmup_iters",
         "lr_decay", "min_lr_frac", "qa_ratio_start", "qa_ratio_end", "qa_ramp_start", "qa_focus_ratio")


def _json(path):
    try:
        with path.open(encoding="utf-8") as f:
            return json.load(f)
    except (ValueError, OSError):
        return None


def check_output(root, out):
    if (out.parent != Path(root) / "model" or out.name.casefold() == "finetune"
            or not safe_child(root, out) or out.exists() and not out.is_dir()):
        raise ValueError("从零训练需要独立的 model/<模型名> 目录，不能经过链接")
    if not out.exists():
        return
    for path in out.iterdir():
        if not safe_child(out, path):
            raise ValueError("模型目录内含链接，不能安全写入")
    if any((out / f).exists() for f in ("config.json", WEIGHTS, "pytorch_model.bin")) and not (
            (out / "chars.json").is_file() and (out / "meta.json").is_file()):
        raise ValueError("该目录已有其他模型，请为从零训练指定独立的模型名")


def weight_digest(folder):
    with (folder / WEIGHTS).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def checkpoints(out, run_id):
    """只列出该轮训练发布过完成标记的断点。其他轮次、半成品和链接不参与恢复或清理。"""
    found = []
    for path in out.glob("checkpoint-*"):
        match = re.fullmatch(r"checkpoint-([1-9]\d*)(?:-[a-f0-9]+)?", path.name)
        if not match or not safe_child(out, path / STATE) or not path.is_dir():
            continue
        state = _json(path / STATE)
        if (isinstance(state, dict) and state.get("origin") == ORIGIN and state.get("run_id") == run_id
                and state.get("kind") in ("best", "forced")):
            found.append((int(match[1]), path, state))
    return sorted(found)


def resume_candidate(out):
    meta = _json(out / "meta.json")
    if isinstance(meta, dict) and meta.get("origin") == "dlqq-scratch-v2":
        raise ValueError("旧断点的词表与样本索引格式已更新，不能混用。请更换模型名后从零训练。")
    if (not isinstance(meta, dict) or meta.get("origin") != ORIGIN
            or not re.fullmatch(r"[a-f0-9]{32}", str(meta.get("run_id", "")))):
        raise ValueError("找不到本版从零训练的记录，不能从现有权重续训。请使用「从零训练」")
    found = checkpoints(out, meta["run_id"])
    if not found:
        raise ValueError("本次训练没有可恢复的 checkpoint，不能用根目录权重代替")
    step, path, state = found[-1]
    if any(not safe_child(out, path / name) or not (path / name).is_file() for name in FILES):
        raise ValueError("续训存档不完整或包含链接，已停止")
    if (type(state.get("global_step")) is not int or step != state["global_step"]
            or meta.get("data_tag") != state.get("data_tag")):
        raise ValueError("存档与本次训练记录不匹配，已停止")
    # 如果只保留定时存档，它可能早于最佳权重。回到该断点时不能覆盖已经更好的根目录。
    state["exported_best"] = meta.get("best_metric")
    return path, state


def check_resume_settings(path, state, config):
    """只查断点元数据。WebUI 可预检，无需打开权重、优化器、词表或语料。"""
    meta = _json(path / "meta.json")
    if (not isinstance(meta, dict) or any(meta.get(k) != state.get(k)
            for k in ("origin", "run_id", "global_step", "data_tag", "best_metric"))
            or state.get("origin") != ORIGIN or not isinstance(meta.get("config"), dict)):
        raise ValueError("续训记录与断点不匹配，请检查模型目录")
    previous = meta["config"]
    changes = [key for key in FIXED if previous.get(key) != config[key]]
    if changes:
        raise ValueError("续训配置不匹配，改动的参数有 " + "、".join(changes))
    metrics = (state.get("best_metric"), state.get("exported_best"))
    if any(type(v) not in (int, float) or not math.isfinite(v) for v in metrics):
        raise ValueError("存档指标无效，已停止续训")
    if state["global_step"] >= config["max_iters"]:
        raise ValueError("存档已达到 max_iters，如需继续训练请先增大 max_iters")
    positions, batch = state.get("positions"), config["batch_size"]
    if (not isinstance(positions, dict)
            or any(type(p) is not int or p < 0 or p % batch for p in positions.values())
            or sum(positions.values()) != state["global_step"] * config["grad_accum"] * batch):
        raise ValueError("采样进度与断点步数不一致，已停止续训")


def validate_resume(path, state, data, config):
    """真正恢复前仍检查语料、词表、权重摘要和各组采样游标。"""
    check_resume_settings(path, state, config)
    if state.get("data_tag") != data.tag or _json(path / "chars.json") != data.chars:
        raise ValueError("续训记录、语料指纹或词表不一致，请从零训练")
    if state.get("weights_sha256") != weight_digest(path):
        raise ValueError("断点权重与存档记录不符，已停止续训")
    data.restore(state.get("positions"))


def prune(out, run_id, config):
    found = checkpoints(out, run_id)
    # 同一步既是最优又是定时存档时只存一份，两个保留规则取并集。
    best = [p for _, p, s in found if s["kind"] == "best"]
    forced = [p for _, p, s in found if s.get("periodic") or s["kind"] == "forced"]
    retained = set()
    for kind, paths in (("best", best), ("forced", forced)):
        keep = config[f"keep_{kind}_checkpoints"]
        if keep:
            retained.update(paths if keep < 0 else paths[-keep:])
    for _, path, _ in found:
        if path in retained:
            continue
        try:
            shutil.rmtree(path)
            print(f"[存档] 清理旧 checkpoint {path.name}")
        except OSError as e:
            print(f"[警告] 无法清理旧 checkpoint {path}，{e}")
