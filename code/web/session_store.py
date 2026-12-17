"""Split session persistence, including crash recovery and legacy conversion."""
import json
import os
import re
import shutil
import threading
from pathlib import Path

import cache_layout as layout

SID = re.compile(r"[0-9a-f]{32}")
WORKSPACE = re.compile(r"[A-Za-z0-9_-]{1,128}")
PARTS = ("history.json", "context.json", "queue.json", "metadata.json")
SUMMARY = ("id", "kind", "workspace_id", "title", "title_source", "created_at", "updated_at", "model")
ASSETS = ("attachments", "media")


def folders(root):
    base = Path(root) / "sessions"
    for pattern in ("chat/*", "agent/*/*", "qq/*/*", "drafts/*"):
        for folder in base.glob(pattern):
            if SID.fullmatch(folder.name) and layout.safe_child(root, folder) and folder.is_dir():
                yield folder


def read_json(file):
    with file.open(encoding="utf-8") as f:
        return json.load(f)


def part_path(folder, name):
    # Importers can read an interrupted commit without modifying the source.
    staged = folder / ".commit" / name
    path = staged if staged.is_file() else folder / name
    if not layout.safe_child(folder, path):
        raise ValueError("无效的会话文件路径")
    return path


def read_metadata(folder):
    meta = read_json(part_path(folder, "metadata.json"))
    if not isinstance(meta, dict) or meta.get("id") != folder.name:
        raise ValueError("会话目录与 ID 不匹配")
    return meta


def read_parts(folder):
    meta = read_metadata(folder)
    data = read_json(part_path(folder, "context.json"))
    data.update({k: meta[k] for k in SUMMARY if k in meta})
    data["history"] = read_json(part_path(folder, "history.json"))
    data["queue"] = read_json(part_path(folder, "queue.json"))
    return data


def split_parts(data):
    """正常保存和旧版导入使用相同的拆分规则，保留未知的上下文字段。"""
    context = dict(data)
    history = context.pop("history", [])
    queue = context.pop("queue", [])
    meta = {k: context.pop(k) for k in SUMMARY if k in context}
    meta["has_user"] = any(isinstance(m, dict) and m.get("role") == "user" for m in history)
    meta["empty"] = not (history or context.get("model_history"))
    return dict(zip(PARTS, (history, context, queue, meta)))


def rewrite_attachments(data, sources, target):
    """Update absolute attachment references when a workspace or install moves."""
    prefixes = [(str(Path(src)) + os.sep, str(target) + os.sep) for src in sources
                if Path(src) != target]
    if not prefixes:
        return data
    def rewrite(value):
        if isinstance(value, str):
            for before, after in prefixes:
                value = value.replace(before, after)
        elif isinstance(value, list):
            return [rewrite(x) for x in value]
        elif isinstance(value, dict):
            return {k: rewrite(v) for k, v in value.items()}
        return value
    return rewrite(data)


def normalize_paths(data, root, sid, target):
    """Rebase paths still held in browser history after archiving a draft or moving a session."""
    # Match only this session's attachment directory and never replace a path
    # belonging to another user message or an unrelated file.
    sep = re.escape(os.sep)
    pattern = re.compile(re.escape(str(root) + os.sep) +
        rf"(?:attachments{sep}{sid}|sessions{sep}(?:(?:agent|qq){sep}[\w-]+|chat|drafts)"
        rf"{sep}{sid}{sep}attachments){sep}")
    def visit(value):
        if isinstance(value, str):
            if "attachments" in value and sid in value:
                return pattern.sub(lambda _: str(target) + os.sep, value)
        elif isinstance(value, list):
            return [visit(v) for v in value]
        elif isinstance(value, dict):
            return {k: visit(v) for k, v in value.items()}
        return value
    return visit(data)


class SessionStore:
    def __init__(self, root):
        self.root = Path(root)
        self.lock = threading.RLock()
        self.index = {}

    def target(self, data):
        sid = data["id"]
        if not SID.fullmatch(sid):
            raise ValueError("会话 ID 不合法")
        wid = str(data.get("workspace_id") or "default")
        if not WORKSPACE.fullmatch(wid):
            raise ValueError("工作区 ID 不合法")
        base = self.root / "sessions"
        if wid.startswith("qq-"):
            base = base / "qq" / wid
        elif data.get("kind") == "agent":
            base = base / "agent" / wid
        else:
            base = base / "chat"
        folder = base / sid
        if not layout.safe_child(self.root, folder):
            raise ValueError("无效的会话目录")
        return folder

    def locate(self, sid):
        if not SID.fullmatch(sid):
            raise ValueError("会话 ID 不合法")
        folder = self.index.get(sid, self.root / "sessions" / "drafts" / sid)
        if not layout.safe_child(self.root, folder):
            raise ValueError("无效的会话目录")
        return folder

    def _finish(self, folder):
        pending = folder / ".commit"
        if not pending.exists():
            return
        if not layout.safe_child(self.root, pending):
            raise ValueError("无效的会话事务目录")
        for name in PARTS:
            if not layout.safe_child(self.root, pending / name):
                raise ValueError("无效的会话事务文件")
            if (pending / name).is_file():
                os.replace(pending / name, folder / name)
        pending.rmdir()

    def load(self, sid):
        with self.lock:
            if sid not in self.index:
                return None
            folder = self.locate(sid)
            self._finish(folder)
            return read_parts(folder)

    def metadata(self):
        with self.lock:
            rows = []
            for sid in self.index:
                try:
                    folder = self.locate(sid)
                    self._finish(folder)
                    rows.append(read_metadata(folder))
                except (ValueError, OSError) as exc:
                    print(f"[会话] 无法读取 {sid} 的元数据：{exc}", flush=True)
            return rows

    def resolve_paths(self, sid, data):
        if not sid or sid not in self.index:
            return data
        return normalize_paths(data, self.root, sid, self.locate(sid) / "attachments")

    def save(self, data, *, history_only=False):
        with self.lock:
            sid = data["id"]
            old, dest = self.locate(sid), self.target(data)
            self._finish(old)
            if old != dest or (dest / "attachments").is_dir():
                data = normalize_paths(data, self.root, sid, dest / "attachments")
            parts = split_parts(data)
            dest.parent.mkdir(parents=True, exist_ok=True)
            if old != dest and dest.exists():
                raise ValueError("目标会话目录已存在，无法覆盖")
            # Stage all four files before publishing a single commit marker.
            stage = old / ".writing"
            if not layout.safe_child(self.root, stage):
                raise ValueError("无效的会话暂存目录")
            stage.mkdir(parents=True, exist_ok=True)
            for name, part in parts.items():
                path = stage / name
                path.unlink(missing_ok=True)  # Discard only an uncommitted part.
                if history_only and old == dest and name in ("context.json", "queue.json"):
                    continue
                with path.open("x", encoding="utf-8") as f:
                    json.dump(part, f, ensure_ascii=False, separators=(",", ":"))
                    f.flush()
                    os.fsync(f.fileno())
            # A crash on either side of the move leaves a discoverable commit.
            stage.rename(old / ".commit")
            if old != dest:
                try:
                    old.rename(dest)
                except OSError:
                    (old / ".commit").rename(stage)
                    raise
            self.index[sid] = dest
            self._finish(dest)
            return True

    def delete(self, sid):
        with self.lock:
            folder = self.locate(sid)
            if folder.is_dir():
                shutil.rmtree(folder)
            self.index.pop(sid, None)

    def upgrade(self):
        with self.lock:
            layout.prepare(self.root)
            self.index.clear()
            for folder in list(folders(self.root)):
                if (folder / ".commit/metadata.json").is_file():
                    dest = self.target(read_metadata(folder))
                    if folder != dest:
                        if dest.exists():
                            raise ValueError(f"无法恢复重复会话 ID：{folder.name}")
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        folder.rename(dest)
                        folder = dest
                self._finish(folder)
                if not (folder / "metadata.json").is_file():
                    continue
                if folder.name in self.index:
                    raise ValueError(f"发现重复会话 ID：{folder.name}")
                self.index[folder.name] = folder
            for file in self.root.glob("session-*.json"):
                sid = file.stem[8:]
                if not SID.fullmatch(sid) or not layout.safe_child(self.root, file):
                    continue
                try:
                    if sid not in self.index:
                        data = read_json(file)
                        if not isinstance(data, dict) or data.get("id") != sid:
                            raise ValueError("会话文件与 ID 不匹配")
                        self.save(data)
                    # Keep the original flat JSON, including fields unknown to this version.
                    layout.relocate(self.root, file, self.root / "backups/legacy" / file.name)
                except (ValueError, TypeError) as exc:
                    print(f"[会话] 保留无法升级的旧文件 {file.name}：{exc}", flush=True)
            for legacy, category in (("attachments", "attachments"), ("dsh_imports", "media")):
                base = self.root / legacy
                if not base.is_dir() or not layout.safe_child(self.root, base):
                    continue
                for folder in base.iterdir():
                    if not SID.fullmatch(folder.name):
                        continue
                    src = folder if category == "attachments" else folder / "media"
                    layout.relocate(self.root, src, self.locate(folder.name) / category)
                    if folder.is_dir() and layout.safe_child(self.root, folder) and not any(folder.iterdir()):
                        folder.rmdir()
                if not any(base.iterdir()):
                    base.rmdir()
            layout.atomic_json(self.root / "version.json", {"schema": layout.SCHEMA}, root=self.root)
