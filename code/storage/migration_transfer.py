"""迁移的文件单元。先准备整组数据，确认目标就绪后才处理来源。"""
import hashlib
import json
import os
import shutil
import stat
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from core import cache_layout

EXCLUDED = {".git", ".dlqq", ".ai_res"}


def check_path(path):
    path = Path(path).absolute()
    if not cache_layout.safe_child(Path(path.anchor), path):
        raise ValueError(f"迁移路径不能经过链接或目录联接：{path}")
    return path


def stamp(path):
    try:
        st = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(st.st_mode) or getattr(st, "st_file_attributes", 0) & 0x400:
        raise ValueError(f"需要普通文件：{path}")
    # 某些编辑器会保留修改时间。小型配置和会话元数据同时比较内容，
    # 不在每次扫描时加载大模型、语料或完整会话历史。
    important = not any(p.casefold() == ".dlqq" for p in path.parts) and (
        path.suffix.lower() == ".properties" or path.name == "metadata.json"
        or path.parent.name == ".cache" and path.suffix in (".json", ".txt")
        or any(part in ("config", "workspaces") for part in path.parts))
    checksum = digest(path).hex() if important and st.st_size <= 1024 * 1024 else None
    return st.st_size, st.st_mtime_ns, st.st_dev, st.st_ino, checksum


def files_under(folder, exclude=()):
    if not folder.exists():
        return
    check_path(folder)
    if not folder.is_dir():
        raise ValueError(f"需要目录：{folder}")
    pending = [folder]
    while pending:
        parent = pending.pop()
        for child in sorted(parent.iterdir()):
            if (child in exclude or child.name.casefold() in EXCLUDED
                    or not cache_layout.safe_child(parent, child)):
                continue
            if child.is_dir():
                pending.append(child)
            elif child.is_file():
                yield child


def read_json(path):
    check_path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except ValueError as exc:
        raise ValueError(f"JSON 格式错误：{path}") from exc
    return data


def digest(path):
    check = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            check.update(block)
    return check.digest()


@dataclass
class File:
    src: Path | None
    dst: Path
    # 同一文件组中，payload 用于需要重映射的 JSON。src、payload 均为空表示移除目标旧成员。
    payload: bytes | None = None
    original: tuple | None = field(init=False)
    current: tuple | None = field(init=False)

    def __post_init__(self):
        self.original = stamp(check_path(self.src)) if self.src else None
        if self.src and not self.original:
            raise ValueError(f"源文件已消失：{self.src}")
        self.current = stamp(check_path(self.dst))

    def check(self):
        if self.src and stamp(check_path(self.src)) != self.original:
            raise ValueError(f"源文件已变化，请重新扫描：{self.src}")
        if stamp(check_path(self.dst)) != self.current:
            raise ValueError(f"目标文件已变化，请重新扫描：{self.dst}")

    def prepare(self, directory, move):
        if self.payload is None and self.src is None:
            return None
        path = directory / "incoming"
        if self.payload is not None:
            path.write_bytes(self.payload)
        else:
            shutil.copy2(self.src, path)
            if path.stat().st_size != self.original[0]:
                raise OSError(f"复制长度不符：{self.src}")
            if move and digest(self.src) != digest(path):
                raise OSError(f"移动校验失败：{self.src}")
        return path


def encode(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def install(files, move=False):
    """每个文件在目标同卷暂存。提交出错时按逆序恢复原文件。"""
    staged, journal, temps = [], [], []
    keep_temp = False
    try:
        for item in files:
            item.check()
            item.dst.parent.mkdir(parents=True, exist_ok=True)
            temp = Path(tempfile.mkdtemp(prefix=".dlqq-import-", dir=item.dst.parent))
            temps.append(temp)
            staged.append((item, item.prepare(temp, move), temp / "previous"))
        for item, incoming, old in staged:
            item.check()
            if item.current:
                item.dst.rename(old)
            journal.append((item.dst, old))
            if incoming:
                incoming.rename(item.dst)
    except Exception:
        try:
            for dest, old in reversed(journal):
                if old.exists():
                    os.replace(old, dest)
                else:
                    dest.unlink(missing_ok=True)
        except OSError as exc:
            keep_temp = True
            raise ValueError(f"恢复目标失败，已保留暂存文件：{old}，{exc}") from exc
        raise
    finally:
        if not keep_temp:
            for path in temps:
                shutil.rmtree(path, ignore_errors=True)


def prune(files, boundary):
    """只清理快照中的普通文件，保留新增、已变化、删除失败的文件。"""
    selected = [item for item in files if item.src]
    left = []
    # 单个旧会话会生成多个目标分片，清理前也要核对没有独立来源的分片。
    for item in files:
        try:
            item.check()
        except (OSError, ValueError):
            left.append(str(item.src or item.dst))
    if left:
        return 0, left
    removed = 0
    for item in selected:
        try:
            item.check()
            item.src.unlink()
            removed += 1
        except (OSError, ValueError):
            left.append(str(item.src))
            continue
        folder = item.src.parent
        while folder != boundary and boundary in folder.parents:
            try:
                folder.rmdir()
            except OSError:
                break
            folder = folder.parent
    return removed, left
