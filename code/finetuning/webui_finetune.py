# -*- coding: utf-8 -*-
r"""微调页的本机预检、独立子进程、日志和状态。启动和停止共用训练页的互斥锁。"""
import os
import time

from core import common
from finetuning.finetune import fingerprint
from finetuning.finetune_sources import Settings, local_models, parse_settings, preflight
from web.webui_runtime import log_tail, raw_publisher, spawn
from web.webui_state import FINETUNE_LOG_DIR, FINETUNE_SCRIPT, HUB, ROOT, STATE


def running(key):
    child = STATE.get(key)
    return bool(child and child.alive())


def status():
    child = STATE.get("finetune")
    code = child.proc.poll() if child else None
    return {"running": bool(child and code is None), "exit_code": code,
            "stopped": bool(STATE.get("finetune_stopped")),
            "config": STATE.get("finetune_config", ""), "output": STATE.get("finetune_output", ""),
            "log": STATE.get("finetune_log", ""), "training": running("train"),
            "installing": running("env_install")}


def read(action, qs):
    if action == "status":
        return status()
    if action == "log":
        name = STATE.get("finetune_log", "")
        data, offset = log_tail(FINETUNE_LOG_DIR, name)
        return {"raw": data, "offset": offset, "log": name}
    if action == "models":
        source = (qs.get("source") or ["hf"])[0]
        return {"models": local_models(ROOT, source)}
    raise ValueError("未知微调查询")


def defaults():
    return Settings(source="hf", base_model="model/chat_demo", data_path="res/chat_demo",
                    output_name="chat_demo_lora").model_dump()


def check(body):
    cfg = parse_settings(body.get("updates") or {})
    return preflight(ROOT, cfg)


def start(body):
    for key, label in (("train", "训练"), ("finetune", "微调"), ("env_install", "安装依赖")):
        if running(key):
            raise RuntimeError(f"正在{label}，请等待完成或先停止")
    name = str(body.get("config") or "")
    path = common.config_path(ROOT, name, "finetune")
    if name != os.path.basename(path) or not os.path.isfile(path) or os.path.islink(path):
        raise ValueError("请选择已保存的微调配置")
    py, reason = common.resolve_python(ROOT)
    if not py:
        raise ValueError(reason)
    cfg = parse_settings(common.load_properties(path))
    if "updates" in body and parse_settings(body["updates"]) != cfg:
        raise ValueError("配置已更改，请核对并保存后再启动")
    plan = preflight(ROOT, cfg)
    if plan["missing"]:
        raise ValueError("请在环境页安装缺失的依赖：" + "、".join(plan["missing"]))
    stamp = time.strftime("%Y%m%d-%H%M%S")
    log = f"finetune/{common.config_stem(name)}-{stamp}-{time.time_ns() % 1000000000:09d}.log"
    args = [py, FINETUNE_SCRIPT, "--config", os.path.relpath(path, ROOT),
            "--expected-config", fingerprint(cfg), "--parent-pid", str(os.getpid())]
    child = spawn(args, log, raw=True, on_raw=raw_publisher(HUB.push, "finetune-raw", log))
    STATE.update(finetune=child, finetune_config=name, finetune_log=log,
                 finetune_output=plan["output"], finetune_stopped=False)
    return status()


def stop():
    if running("finetune"):
        STATE["finetune"].stop()
        if running("finetune"):
            raise RuntimeError("微调进程尚未退出，请稍后重试")
        STATE["finetune_stopped"] = True
    return status()
