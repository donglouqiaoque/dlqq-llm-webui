# -*- coding: utf-8 -*-
r"""旧版应用数据迁移。

把旧版 dlqq-llm 应用根目录里的用户数据复制到当前 WebUI 根目录。
只允许迁移下面固定白名单里的路径，任何来自请求的字符串都不会直接当路径使用：
    · 旧版路径只作为“根目录”校验，必须含 code\train.py 或 code\config\version.json；
    · 分类、条目全部写死在 CATEGORY_DEFS 里，复制目标由当前工程根拼接得到；
    · 目录里的符号链接如果指向旧版根目录之外，直接跳过，不跟随。

备份：会话、配置（含 properties\ 训练参数）、QQ 根工作区、默认 Agent 工作区
在覆盖前先复制到 .runtime\migration-backups\<时间戳>\；模型和语料体积大，
不备份，直接合并复制。训练缓存（train-logs\、data-*.bin、meta-*.json）始终跳过。
"""
import fnmatch
import glob
import os
import shutil
import threading
import time

from webui_state import *  # noqa: F401,F403

# 旧版应用根目录标记：命中任意一个才认作旧版应用。
OLD_ROOT_MARKERS = (
    os.path.join("code", "train.py"),
    os.path.join("code", "config", "version.json"),
)
MIGRATION_BACKUP_ROOT = os.path.join(ROOT, ".runtime", "migration-backups")
# 训练缓存不迁移：切词日志、numpy 缓存和对应 meta 文件。
TRAIN_CACHE_DIRS = frozenset({"train-logs"})
TRAIN_CACHE_FILES = ("data-*.bin", "meta-*.json")
# 同一时间只允许一个迁移任务，避免两个请求互相覆盖目标目录。
MIGRATION_LOCK = threading.Lock()

_CACHE_CONFIG_FILES = (
    ".cache/openai_apis.json",
    ".cache/openai_model_overrides.json",
    ".cache/openai_status.json",
    ".cache/mcp_servers.json",
    ".cache/mcp_status.json",
    ".cache/qq_bot.json",
    ".cache/qq_workspaces.json",
    ".cache/ragflow.json",
    ".cache/ragflow-trace.jsonl",
    ".cache/api_test.json",
    ".cache/ollama_url.txt",
)

# 白名单分类。entries 里每项是 (类型, 相对旧版根目录的路径)：
#   file = 单个文件，dir = 整个目录，glob = 只匹配一级文件（不递归）。
# backup=True 的分类在复制前先备份当前工程里的同名数据。
CATEGORY_DEFS = (
    {
        "key": "sessions",
        "label": "会话与工作区",
        "path": ".cache/session-*.json、.cache/workspaces.json、"
                ".cache/workspace.json、.cache/session_backups",
        "entries": (
            ("glob", ".cache/session-*.json"),
            ("file", ".cache/workspaces.json"),
            ("file", ".cache/workspace.json"),
            ("dir", ".cache/session_backups"),
        ),
        "default": True,
        "backup": True,
    },
    {
        "key": "attachments",
        "label": "附件与导入媒体",
        "path": ".cache/attachments、.cache/dsh_imports",
        "entries": (
            ("dir", ".cache/attachments"),
            ("dir", ".cache/dsh_imports"),
        ),
        "default": True,
        "backup": True,
    },
    {
        "key": "config",
        "label": "配置与训练参数",
        "path": ".cache 下的 API/MCP/QQ/RAG 配置、properties/",
        "entries": tuple(("file", rel) for rel in _CACHE_CONFIG_FILES)
                   + (("dir", "properties"),),
        "default": True,
        "backup": True,
    },
    {
        "key": "qq_workspace",
        "label": "QQ 根工作区",
        "path": ".runtime/qqbot",
        "entries": (("dir", ".runtime/qqbot"),),
        "default": True,
        "backup": True,
    },
    {
        "key": "default_workspace",
        "label": "默认 Agent 工作区",
        "path": ".runtime/default_workspace",
        "entries": (("dir", ".runtime/default_workspace"),),
        "default": True,
        "backup": True,
    },
    {
        "key": "model",
        "label": "模型权重",
        "path": "model/",
        "entries": (("dir", "model"),),
        "default": False,
        "backup": False,
        "large": True,
    },
    {
        "key": "res",
        "label": "语料",
        "path": "res/",
        "entries": (("dir", "res"),),
        "default": False,
        "backup": False,
        "large": True,
    },
)


# ---------------------------------------------------------------- 基础工具
def _join_rel(base, rel):
    """把白名单里的相对路径（用 / 分隔）拼到 base 下。"""
    return os.path.join(base, *str(rel).split("/"))


def _rel_path(base, path):
    return os.path.relpath(path, base).replace(os.sep, "/")


def _real(path):
    return os.path.normcase(os.path.realpath(os.path.abspath(path)))


def _within(path, base):
    """path 是否位于 base 内部（含自身），用于防止越界复制。"""
    try:
        target = _real(path)
        root = _real(base)
    except OSError:
        return False
    return target == root or target.startswith(root + os.sep)


def _blocked_name(name):
    """训练缓存文件名/目录名，扫描和复制都跳过。"""
    low = str(name or "").casefold()
    if low in TRAIN_CACHE_DIRS:
        return True
    return any(fnmatch.fnmatchcase(low, pattern) for pattern in TRAIN_CACHE_FILES)


def _is_link_escape(base, path):
    """符号链接指向 base 之外时跳过，避免跟随到任意路径。"""
    try:
        if not os.path.islink(path):
            return False
        return not _within(path, base)
    except OSError:
        return True


def _file_size(path):
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def _walk_files(src_dir, base_root):
    """递归列出目录里的真实文件；跳过训练缓存和越界符号链接。"""
    out = []
    pending = [src_dir]
    while pending:
        current = pending.pop()
        try:
            names = sorted(os.listdir(current))
        except OSError:
            continue
        for name in names:
            if _blocked_name(name):
                continue
            full = os.path.join(current, name)
            if _is_link_escape(base_root, full):
                continue
            if os.path.isdir(full):
                pending.append(full)
            elif os.path.isfile(full):
                out.append(full)
    return out


# ---------------------------------------------------------------- 目录校验
def _resolve_old_root(raw_path):
    """校验旧版应用根目录，返回规范化的绝对路径。"""
    raw = str(raw_path or "").strip().strip('"').strip("'")
    if not raw:
        raise ValueError("请先选择旧版应用根目录")
    old_root = os.path.abspath(os.path.expanduser(raw))
    if not os.path.isdir(old_root):
        raise ValueError(f"旧版应用根目录不存在或不是目录：{old_root}")
    if not any(os.path.isfile(os.path.join(old_root, marker))
               for marker in OLD_ROOT_MARKERS):
        raise ValueError(
            "不是旧版应用根目录：应包含 code\\train.py 或 code\\config\\version.json")
    if _real(old_root) == _real(ROOT):
        raise ValueError("旧版应用根目录不能是当前 WebUI 根目录")
    return old_root


def _category_sources(root, category):
    """列出某个分类在 root 下真实存在的白名单来源。"""
    sources = []
    for kind, rel in category["entries"]:
        if not _within(_join_rel(root, rel), root):
            continue
        full = _join_rel(root, rel)
        if kind == "file":
            if os.path.isfile(full) and not _blocked_name(os.path.basename(full)):
                sources.append(("file", full, rel))
        elif kind == "dir":
            if os.path.isdir(full):
                sources.append(("dir", full, rel))
        elif kind == "glob":
            for path in sorted(glob.glob(full)):
                if not os.path.isfile(path):
                    continue
                if _blocked_name(os.path.basename(path)):
                    continue
                sources.append(("file", path, _rel_path(root, path)))
    return sources


def _selected_categories(categories):
    """校验请求里的分类 key，按 CATEGORY_DEFS 顺序返回定义。"""
    if isinstance(categories, str):
        categories = [categories]
    if not isinstance(categories, (list, tuple)):
        raise ValueError("至少选择一个迁移分类")
    wanted = []
    for raw in categories:
        key = str(raw or "").strip()
        if key and key not in wanted:
            wanted.append(key)
    if not wanted:
        raise ValueError("至少选择一个迁移分类")
    known = {item["key"] for item in CATEGORY_DEFS}
    unknown = [key for key in wanted if key not in known]
    if unknown:
        raise ValueError("未知的迁移分类：" + "、".join(unknown))
    return [item for item in CATEGORY_DEFS if item["key"] in wanted]


def _plan_category(root, category):
    """生成 (分类 key, 类型, 源路径, 目标路径, 相对路径) 计划项。"""
    plan = []
    for kind, src, rel in _category_sources(root, category):
        dest = _join_rel(ROOT, rel)
        if not _within(dest, ROOT):
            raise ValueError(f"迁移目标路径越界：{rel}")
        plan.append({"category": category["key"], "kind": kind,
                     "src": src, "dest": dest, "rel": rel})
    return plan


def _validate_plan(plan):
    """复制前先检查目标冲突，避免复制到一半才发现目标被文件/目录占用。"""
    for item in plan:
        dest = item["dest"]
        if item["kind"] == "file":
            if os.path.isdir(dest):
                raise ValueError(f"目标路径是目录，无法写入文件：{dest}")
        else:
            if os.path.exists(dest) and not os.path.isdir(dest):
                raise ValueError(f"目标路径是文件，无法写入目录：{dest}")


# ---------------------------------------------------------------- 扫描
def _scan_category(root, category):
    count = 0
    total_bytes = 0
    exists = False
    for kind, full, _rel in _category_sources(root, category):
        exists = True
        if kind == "file":
            count += 1
            total_bytes += _file_size(full)
            continue
        files = _walk_files(full, root)
        count += len(files)
        total_bytes += sum(_file_size(path) for path in files)
    return {
        "key": category["key"],
        "label": category["label"],
        "path": category["path"],
        "count": count,
        "bytes": total_bytes,
        "exists": exists,
        "default": bool(category.get("default")),
        "large": bool(category.get("large")),
    }


def scan_migration(raw_path):
    """校验旧版应用目录并统计每个分类的可迁移文件数、体积。"""
    old_root = _resolve_old_root(raw_path)
    categories = [_scan_category(old_root, item) for item in CATEGORY_DEFS]
    return {"old_root": old_root, "categories": categories}


# ---------------------------------------------------------------- 备份
def _backup_target_path(rel):
    return _join_rel(ROOT, rel)


def _backup_current(selected):
    """把当前会被覆盖的数据备份到 .runtime\\migration-backups\\<时间戳>\\。

    返回备份目录绝对路径；没有需要备份的数据时返回空字符串。
    """
    targets = []
    for category in selected:
        if not category.get("backup"):
            continue
        for item in _plan_category(ROOT, category):
            targets.append(item)
    if not targets:
        return ""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    base = os.path.join(MIGRATION_BACKUP_ROOT, stamp)
    index = 1
    while os.path.exists(base):
        base = os.path.join(MIGRATION_BACKUP_ROOT, f"{stamp}-{index}")
        index += 1
    os.makedirs(base, exist_ok=True)
    for item in targets:
        dest = os.path.join(base, *item["rel"].split("/"))
        if item["kind"] == "file":
            parent = os.path.dirname(dest)
            if parent:
                os.makedirs(parent, exist_ok=True)
            shutil.copy2(item["src"], dest)
        else:
            os.makedirs(os.path.dirname(dest) or base, exist_ok=True)
            _copy_dir_tree(item["src"], dest, ROOT, overwrite=True)
    return base


# ---------------------------------------------------------------- 复制
def _copy_dir_tree(src, dest, base_root, overwrite=True):
    """合并复制目录（dirs_exist_ok=True），返回本次复制的文件数和字节数。"""
    stats = {"files": 0, "bytes": 0, "skipped": 0}

    def ignore(dir_path, names):
        blocked = set()
        rel_dir = os.path.relpath(dir_path, src)
        target_dir = dest if rel_dir == os.curdir else os.path.join(dest, rel_dir)
        for name in names:
            full = os.path.join(dir_path, name)
            if _blocked_name(name) or _is_link_escape(base_root, full):
                blocked.add(name)
                continue
            if not os.path.isfile(full):
                continue
            target = os.path.join(target_dir, name)
            if os.path.exists(target) and not overwrite:
                blocked.add(name)
                stats["skipped"] += 1
                continue
            stats["files"] += 1
            stats["bytes"] += _file_size(full)
        return blocked

    os.makedirs(os.path.dirname(dest) or dest, exist_ok=True)
    shutil.copytree(src, dest, dirs_exist_ok=True, ignore=ignore)
    return stats


def _copy_plan_item(item, overwrite):
    if item["kind"] == "file":
        if os.path.exists(item["dest"]) and not overwrite:
            return {"files": 0, "bytes": 0, "skipped": 1}
        parent = os.path.dirname(item["dest"])
        if parent:
            os.makedirs(parent, exist_ok=True)
        shutil.copy2(item["src"], item["dest"])
        return {"files": 1, "bytes": _file_size(item["src"]), "skipped": 0}
    stats = _copy_dir_tree(item["src"], item["dest"], ROOT,
                           overwrite=overwrite)
    return stats


def run_migration(raw_path, categories=None, overwrite=True):
    """迁移所选分类；先备份当前会被覆盖的数据，再逐项合并复制。

    返回 old_root、backup_dir、每个分类的复制统计和 restart_required。
    只复制 CATEGORY_DEFS 白名单里的路径；模型/语料不备份直接合并复制。
    """
    selected = _selected_categories(categories)
    if not MIGRATION_LOCK.acquire(blocking=False):
        raise ValueError("已有数据迁移正在进行，请等待当前迁移完成")
    try:
        old_root = _resolve_old_root(raw_path)
        plan = []
        for category in selected:
            plan.extend(_plan_category(old_root, category))
        _validate_plan(plan)
        backup_dir = _backup_current(selected)

        results = {
            category["key"]: {"key": category["key"],
                              "label": category["label"],
                              "files": 0, "bytes": 0, "skipped": 0}
            for category in selected
        }
        for item in plan:
            stats = _copy_plan_item(item, bool(overwrite))
            target = results[item["category"]]
            for name in ("files", "bytes", "skipped"):
                target[name] += stats.get(name, 0)
        present = {item["category"] for item in plan}
        for item in results.values():
            item["exists"] = item["key"] in present
        # QQ 根目录是旧应用的绝对路径；迁移到当前应用后必须指向当前
        # 的 .runtime/qqbot，否则重启后 QQ 页仍会去找旧版目录。
        if "config" in present:
            qq_state = os.path.join(ROOT, ".cache", "qq_workspaces.json")
            if os.path.isfile(qq_state):
                try:
                    import json
                    with open(qq_state, "r", encoding="utf-8") as f:
                        qq_data = json.load(f)
                    if isinstance(qq_data, dict):
                        qq_data["root"] = os.path.join(
                            ROOT, ".runtime", "qqbot")
                        with open(qq_state, "w", encoding="utf-8") as f:
                            json.dump(qq_data, f, ensure_ascii=False, indent=2)
                except (OSError, ValueError):
                    pass
        total_files = sum(item["files"] for item in results.values())
        total_bytes = sum(item["bytes"] for item in results.values())
        return {
            "old_root": old_root,
            "backup_dir": backup_dir,
            "categories": [results[category["key"]] for category in selected],
            "total_files": total_files,
            "total_bytes": total_bytes,
            "restart_required": True,
        }
    finally:
        MIGRATION_LOCK.release()
