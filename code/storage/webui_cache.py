"""Inventory and retention for explicitly disposable application files."""
import hashlib
import json
import os
import threading
import time

from core import cache_layout as layout
from storage import session_store
from web import webui_runtime
from web.webui_state import STATE

LOCK = threading.RLock()
DEFAULT = {"training_days": 0, "training_gib": 0, "log_keep": 20,
           "temp_days": 7, "auto": False}
LIMITS = {"training_days": 3650, "training_gib": 65536, "log_keep": 10000, "temp_days": 3650}
GROUPS = {
    "training": "训练切词缓存", "logs": "运行日志", "detection": "模型与工具检测",
    "temp": "临时文件", "sessions": "会话、附件和媒体", "config": "配置和配置备份",
    "workspaces": "工作区注册表", "runtime": "中断恢复数据", "backups": "历史备份",
    "other": "其他文件",
}
LOG_TYPES = {"train", "finetune", "env", "server", "chat", "sign"}
DETECTION = {"api.json", "mcp.json", "cli.json"}


def validate(values):
    if not isinstance(values, dict) or type(values.get("auto")) is not bool:
        raise ValueError("缓存策略格式无效")
    result = {"auto": values["auto"]}
    for key, maximum in LIMITS.items():
        value = values.get(key)
        if type(value) is not int or not 0 <= value <= maximum:
            raise ValueError(f"{key} 应为 0 到 {maximum} 的整数")
        result[key] = value
    return result


def policy(root):
    path = root / "config/cache.json"
    if not layout.safe_child(root, path):
        return DEFAULT.copy()
    try:
        return validate(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return DEFAULT.copy()


def _files(root):
    if not layout.safe_child(root, root):
        raise ValueError("缓存目录不能经过链接")
    pending = [root]
    while pending:
        folder = pending.pop()
        try:
            entries = list(folder.iterdir())
        except FileNotFoundError:
            continue
        for file in entries:
            if not layout.safe_child(root, file):
                continue
            try:
                if file.is_dir():
                    pending.append(file)
                elif file.is_file():
                    yield file, file.stat()
            except FileNotFoundError:
                continue


def inventory(root, rules):
    groups = {key: {"key": key, "label": label, "bytes": 0, "files": 0}
              for key, label in GROUPS.items()}
    logs, training, actions = {}, {}, {}
    issues = {"incomplete": 0, "drafts": 0, "legacy": 0, "orphan_media": 0}
    now = time.time()
    busy = bool(STATE.get("train") and STATE["train"].alive())
    active = {os.path.normcase(os.path.abspath(c.log.name)) for c in list(webui_runtime.CHILDREN)
              if c.log and not c.log.closed}
    def add(key, row):
        actions.setdefault(key, []).append(row)
    def expired(stamp, days):
        return days > 0 and now - stamp >= days * 86400

    for file, st in _files(root):
        parts = file.relative_to(root).parts
        key = parts[0] if parts[0] in groups else "other"
        groups[key]["files"] += 1
        groups[key]["bytes"] += st.st_size
        row = (file, st.st_size, st.st_mtime_ns)
        if (key == "training" and len(parts) == 3 and layout.TAG.fullmatch(parts[1])
                and parts[2] in ("data.bin", "meta.json")):
            training.setdefault(parts[1], []).append(row)
        elif (key == "logs" and len(parts) == 3 and parts[1] in LOG_TYPES
              and file.suffix == ".log" and os.path.normcase(str(file)) not in active):
            logs.setdefault(parts[1], []).append(row)
        elif key == "detection" and len(parts) == 2 and parts[1] in DETECTION:
            add("detection", row)
        elif key == "temp" and file.suffix == ".tmp" and expired(st.st_mtime, rules["temp_days"]):
            add("temp", row)
        elif key == "other" and file.name.startswith("session-") and file.suffix == ".json":
            issues["legacy"] += 1

    for folder in session_store.folders(root):
        if folder.parent.name == "drafts":
            issues["drafts"] += 1
        elif not (folder / "metadata.json").exists() and any(
                (folder / name).is_dir() for name in session_store.ASSETS):
            issues["orphan_media"] += 1

    for rows in logs.values():
        rows.sort(key=lambda x: x[2], reverse=True)
        for row in rows[rules["log_keep"]:]:
            add("logs", row)
    remaining = sum(row[1] for rows in training.values() for row in rows)
    cap = rules["training_gib"] * 1024 ** 3
    entries = []
    for tag, rows in sorted(training.items(), key=lambda pair: max(r[2] for r in pair[1])):
        size = sum(r[1] for r in rows)
        last = max(r[2] for r in rows) / 1e9
        incomplete = len(rows) != 2
        issues["incomplete"] += int(incomplete)
        due = expired(last, rules["training_days"]) or bool(cap and remaining > cap)
        if due:
            remaining -= size
        entries.append({"tag": tag, "bytes": size, "last": last, "incomplete": incomplete,
                        "due": due, "busy": busy})
        if not busy:
            for row in rows:
                add("train-" + tag, row)
                if due:
                    add("training", row)
    summary = {}
    for key, rows in actions.items():
        digest = hashlib.sha256()
        for file, size, stamp in sorted(rows):
            digest.update(f"{file.relative_to(root)}|{size}|{stamp}\n".encode("utf-8"))
        summary[key] = {"bytes": sum(r[1] for r in rows), "files": len(rows),
                        "revision": digest.hexdigest()}
    return {"groups": list(groups.values()), "training": entries, "issues": issues,
            "actions": summary, "busy": busy, "policy": rules}, actions


def _clean(root, rows):
    count = freed = 0
    folders = set()
    for file, size, stamp in rows:
        if not layout.safe_child(root, file):
            continue
        try:
            st = file.stat()
            if (st.st_size, st.st_mtime_ns) != (size, stamp):
                continue
            file.unlink()
            count += 1
            freed += size
            if file.parent.parent == root / "training":
                folders.add(file.parent)
        except OSError:
            continue
    for folder in folders:
        try:
            if layout.safe_child(root, folder):
                folder.rmdir()  # Only empty fingerprint folders.
        except OSError:
            pass
    return {"removed": count, "freed": freed, "skipped": len(rows) - count}


def manage(request=None, *, startup=False):
    root = layout.ROOT
    if request is not None and not isinstance(request, dict):
        raise ValueError("缓存请求必须是对象")
    with LOCK:
        rules = policy(root)
        if startup and not rules["auto"]:
            return
        if request is not None and request.get("action") == "policy":
            rules = validate(request.get("policy"))
            layout.atomic_json(root / "config/cache.json", rules)
        report, actions = inventory(root, rules)
        if startup:
            for key in ("training", "logs", "temp"):
                _clean(root, actions.get(key, []))
        elif request is not None and request.get("action") != "policy":
            key = str(request.get("action") or "")
            if key not in actions or request.get("revision") != report["actions"][key]["revision"]:
                raise ValueError("清理范围已变化或文件正在使用，请刷新后重试")
            result = _clean(root, actions[key])
            report, _ = inventory(root, rules)
            report["result"] = result
        return report
