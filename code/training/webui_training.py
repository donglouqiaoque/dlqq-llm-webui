# -*- coding: utf-8 -*-
r"""从零训练页的表单、只读预检和进程状态。控制台不导入训练依赖或加载权重。"""
import os
from pathlib import Path

from core import cache_layout, common
from training import train, training_checkpoint as checkpoint
from training.training_records import list_corpus_files
from web.webui_state import ROOT, STATE


def defaults():
    # properties 暴露模型名，不给表单传任意权重路径或续训开关。
    values = train.CONFIG.copy()
    values.pop("resume")
    values["model"] = os.path.basename(values.pop("out_path"))
    values["data_path"] = ""
    return values


def settings(props, *, form=False):
    """与 train.py 共用类型转换及参数范围，表单输入有误时禁止悄悄回退到默认值。"""
    if not isinstance(props, dict) or not props:
        raise ValueError("请选择训练配置并填写训练参数")
    if "base_model" in props or "output_name" in props:
        raise ValueError("训练页只接受从零训练配置")
    if form:
        unknown = props.keys() - defaults().keys()
        if unknown:
            raise ValueError("未知训练参数：" + "、".join(sorted(unknown)))
        if not str(props.get("model") or "").strip() or not str(props.get("data_path") or "").strip():
            raise ValueError("请填写模型名和语料目录")
    cfg = train.CONFIG.copy()
    values = {}
    for key, raw in props.items():
        if key == "resume" or (key not in cfg and key != "model"):
            continue
        value = str(raw).strip()
        if not isinstance(raw, (str, int, float)) or any(c in str(raw) for c in ("\r", "\n", "\0")):
            raise ValueError(f"{key} 必须为单行参数")
        if key == "model" and (not value or "/" in value or "\\" in value):
            raise ValueError("模型名不能为空或包含目录")
        if type(cfg.get(key)) is bool and value.lower() not in (
                "1", "true", "yes", "y", "on", "0", "false", "no", "n", "off"):
            raise ValueError(f"{key} 需要布尔值")
        if type(cfg.get(key)) is int:
            try:
                if not float(value).is_integer():
                    raise ValueError
            except (ValueError, OverflowError):
                raise ValueError(f"{key} 需要整数") from None
        values[key] = value
    ignored = common.apply_properties(cfg, values, root=ROOT)
    if ignored:
        raise ValueError("训练参数类型有误：" + "、".join(ignored))
    if not cfg["cache_dir"]:
        raise ValueError("请填写缓存根目录，默认使用 .cache")
    train.validate_settings(cfg)
    return cfg


def check(updates):
    """不创建缓存，不读取语料正文。断点预检只核对元数据和必需文件。"""
    cfg = settings(updates, form=True)
    corpus = common.resolve_path(ROOT, cfg["data_path"])
    if not os.path.isdir(corpus):
        raise ValueError(f"语料路径必须是已存在的目录：{corpus}")
    files = list_corpus_files(corpus)
    size = sum(os.path.getsize(path) for path in files)
    if not size:
        raise ValueError("语料目录中没有非空的 TXT、JSONL、NDJSON 或 JSON 文件")
    cache = Path(common.resolve_path(ROOT, cfg["cache_dir"]))
    if (not cache_layout.safe_child(cache, cache / "training")
            or any(p.exists() and not p.is_dir() for p in (cache, cache / "training"))):
        raise ValueError("训练缓存目录不能是文件或链接")
    out = Path(ROOT) / cfg["out_path"]
    checkpoint.check_output(ROOT, out)
    existing = any((out / name).exists() for name in (checkpoint.WEIGHTS, "pytorch_model.bin", "meta.json"))
    step, reason = None, ""
    try:
        folder, state = checkpoint.resume_candidate(out)
        checkpoint.check_resume_settings(folder, state, cfg)
        step = state["global_step"]
    except ValueError as exc:
        # 新目录或断点不匹配并不妨碍从零训练。两种操作的检查结果单独呈现。
        reason = str(exc)
    return {"corpus": corpus, "files": len(files), "bytes": size, "output": str(out),
            "existing": existing, "resume_step": step, "resume_error": reason}


def status():
    child = STATE.get("train")
    finetune, installer = STATE.get("finetune"), STATE.get("env_install")
    code = child.proc.poll() if child else None
    return {"running": bool(child and code is None), "exit_code": code,
            "stopped": bool(STATE.get("train_stopped")), "resume": bool(STATE.get("train_resume")),
            "config": STATE.get("train_config", ""), "output": STATE.get("train_output", ""),
            "max_iters": STATE.get("train_max_iters"), "log": STATE.get("train_log", ""),
            "finetuning": bool(finetune and finetune.alive()),
            "installing": bool(installer and installer.alive())}


def stop():
    child = STATE.get("train")
    if child and child.alive():
        child.stop()
        if child.alive():
            raise RuntimeError("训练进程尚未退出，请稍后重试")
        STATE["train_stopped"] = True
    return status()
