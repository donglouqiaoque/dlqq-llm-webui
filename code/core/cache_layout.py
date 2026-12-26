"""Application data layout. Importing this module never touches user data."""
import json
import os
import re
import stat
import uuid
from pathlib import Path

from core import common

ROOT = Path(common.find_root()) / ".cache"
SCHEMA = 2
CONFIG = {
    "openai_apis.json": "config/api/providers.json",
    "openai_model_overrides.json": "config/api/model_overrides.json",
    "ollama_url.txt": "config/api/ollama_url.txt",
    "api_test.json": "config/api/api_test.json",
    "mcp_servers.json": "config/mcp/servers.json",
    "qq_bot.json": "config/qq/bot.json",
    "ragflow.json": "config/rag/ragflow.json",
    "openai_status.json": "detection/api.json",
    "mcp_status.json": "detection/mcp.json",
    "ragflow-trace.jsonl": "logs/rag/trace.jsonl",
}
LEGACY = {
    **CONFIG,
    "workspace.json": "workspaces/legacy.json",
    "workspaces.json": "workspaces/agent.json",
    "qq_workspaces.json": "workspaces/qq.json",
    "cfg-backup": "config/backups",
    "session_backups": "backups/sessions",
    "agent_runtime": "runtime/agent",
    "restart-state.json": "runtime/restart-state.json",
    "train-logs": "logs",
}
TAG = re.compile(r"[0-9a-f]{10}")


def path(relative):
    return str(ROOT / relative)


def config(name):
    return path(CONFIG[name])


def safe_child(base, child):
    """Reject traversal, symlinks and Windows junctions, including intermediate ones."""
    base, child = Path(base).absolute(), Path(child).absolute()
    try:
        parts = child.relative_to(base).parts
        current = base
        for part in ("", *parts):
            if part == "..":
                return False
            current = current / part
            try:
                st = current.lstat()
            except FileNotFoundError:
                continue
            if stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & 0x400:
                return False
        return True
    except (ValueError, OSError):
        return False


def atomic_json(target, data, *, root=None, indent=None):
    """Keep aborted writes in the same volume's disposable temp directory."""
    root = Path(root) if root is not None else ROOT
    target = Path(target)
    temp = root / "temp"
    if not safe_child(root, target) or not safe_child(root, temp):
        raise ValueError("无效的缓存写入路径")
    target.parent.mkdir(parents=True, exist_ok=True)
    temp.mkdir(parents=True, exist_ok=True)
    tmp = temp / (uuid.uuid4().hex + ".tmp")
    try:
        with tmp.open("x", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=indent,
                      separators=None if indent else (",", ":"))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)


def relocate(base, src, dest):
    """Same-volume upgrade, merge directories without overwriting newer data."""
    if not src.exists() or not safe_child(base, src) or not safe_child(base, dest):
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not dest.exists():
        src.rename(dest)
    elif src.is_dir() and dest.is_dir():
        for entry in src.iterdir():
            relocate(base, entry, dest / entry.name)
        if not any(src.iterdir()):
            src.rmdir()


def training_paths(base, tag):
    if not TAG.fullmatch(tag):
        raise ValueError("无效的训练缓存指纹")
    base = Path(base)
    folder = base / "training" / tag
    if not safe_child(base, folder):
        raise ValueError("训练缓存目录不能经过链接")
    folder.mkdir(parents=True, exist_ok=True)
    for legacy, name in [(f"data-{tag}.bin", "data.bin"), (f"meta-{tag}.json", "meta.json")]:
        if not safe_child(base, folder / name):
            raise ValueError("训练缓存文件不能经过链接")
        relocate(base, base / legacy, folder / name)
    return str(folder / "data.bin"), str(folder / "meta.json")


def prepare(root):
    root = Path(root)
    version = root / "version.json"
    if not safe_child(root, version):
        raise ValueError("无效的应用数据版本文件路径")
    if version.is_file():
        marker = json.loads(version.read_text(encoding="utf-8"))
        if not isinstance(marker, dict) or type(marker.get("schema")) is not int:
            raise ValueError("应用数据版本文件格式无效，未执行升级")
        if marker["schema"] > SCHEMA:
            raise ValueError("应用数据由更高版本创建，请使用对应版本打开")
    for old, new in LEGACY.items():
        relocate(root, root / old, root / new)
    for pattern in ("data-*.bin", "meta-*.json"):
        for file in root.glob(pattern):
            tag = file.stem[5:]
            if TAG.fullmatch(tag):
                training_paths(root, tag)
    for relative in {str(Path(dest).parent) for dest in LEGACY.values()} | {
            "config/backups", "runtime/agent", "sessions", "training", "temp",
            "backups", "logs/launcher", "logs/cli", "logs/qq"}:
        if not safe_child(root, root / relative):
            raise ValueError(f"应用数据目录不能经过链接：{relative}")
        (root / relative).mkdir(parents=True, exist_ok=True)
    # A pre-upgrade launcher may still be writing to the old path on Windows.
    try:
        relocate(root, root / "launcher.log", root / "logs/launcher/previous.log")
    except PermissionError:
        pass
