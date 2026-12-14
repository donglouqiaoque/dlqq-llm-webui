# -*- coding: utf-8 -*-
r"""旧版应用数据迁移。

把旧版 dlqq-llm 应用根目录里的用户数据复制到当前 WebUI 根目录。
只允许迁移 CATEGORY_DEFS 白名单里的路径，任何来自请求的字符串都不会直接当路径使用：
    · 旧版路径只作为“根目录”校验，必须含 code\train.py 或 code\config\version.json；
    · 常规分类的条目写死在 CATEGORY_DEFS 里；会话、工作区、QQ 和默认工作区文件
      通过受限的语义迁移逻辑处理；
    · 扫描和复制时跳过符号链接和目录联接。

备份：properties、附件、配置、会话、QQ 和默认 Agent 工作区在覆盖前先复制到
.runtime\migration-backups\<时间戳>\；模型、语料和训练缓存默认体积大，不备份。
训练缓存只有勾选“缓存文件”分类时才复制，其他分类仍然跳过。
"""
import fnmatch
import glob
import hashlib
import json
import os
import shutil
import threading
import time
from pathlib import Path

import session_store
from webui_state import *  # noqa: F401,F403

# 旧版应用根目录标记：命中任意一个才认作旧版应用。
OLD_ROOT_MARKERS = (
    os.path.join("code", "train.py"),
    os.path.join("code", "config", "version.json"),
)
MIGRATION_BACKUP_ROOT = os.path.join(ROOT, ".runtime", "migration-backups")
# 训练缓存分类启用时必须允许这些文件，其他分类仍然跳过它们。
TRAIN_CACHE_DIRS = frozenset({"train-logs"})
TRAIN_CACHE_FILES = ("data-*.bin", "meta-*.json")
# 同一时间只允许一个迁移任务，避免两个请求互相覆盖目标目录。
MIGRATION_LOCK = threading.Lock()

# 白名单分类。entries 里每项是 (类型, 相对旧版根目录的路径)：
#   file = 单个文件，dir = 整个目录，glob = 只匹配一级文件（不递归）。
# backup=True 的分类在复制前先备份当前工程里的同名数据。
# 会话、工作区、QQ 和默认工作区文件由 custom 类型单独处理。
CATEGORY_DEFS = (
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
    {
        "key": "properties",
        "label": "模型配置文件（properties）",
        "path": "properties/",
        "entries": (("dir", "properties"),),
        "default": True,
        "backup": True,
    },
    {
        "key": "chat",
        "label": "对话会话",
        "path": ".cache/sessions/chat 与旧版对话会话",
        "entries": (),
        "default": True,
        "backup": True,
        "custom": "chat",
    },
    {
        "key": "attachments",
        "label": "附件与导入媒体",
        "path": "会话附件、草稿附件和 DSH 导入媒体",
        "entries": (),
        "default": True,
        "backup": True,
    },
    {
        "key": "agent_nondefault",
        "label": "Agent 非默认工作区（会话 + 工作区，不迁移文件）",
        "path": "Agent 非默认工作区注册信息和会话（兼容旧版）",
        "entries": (),
        "default": True,
        "backup": True,
        "custom": "agent_nondefault",
    },
    {
        "key": "agent_default",
        "label": "Agent 默认工作区会话",
        "path": "Agent 默认工作区会话（兼容旧版）",
        "entries": (),
        "default": True,
        "backup": True,
        "custom": "agent_default",
    },
    {
        "key": "agent_default_files",
        "label": "Agent 默认工作区文件",
        "path": ".runtime/default_workspace",
        "entries": (),
        "default": False,
        "backup": True,
        "custom": "default_files",
    },
    {
        "key": "qq",
        "label": "QQ 机器人（根工作区 + 会话 + 工作区）",
        "path": "旧工程 QQ 注册表记录的根工作区",
        "entries": (),
        "default": True,
        "backup": True,
        "custom": "qq",
    },
    {
        "key": "cache",
        "label": "缓存文件",
        "path": "训练指纹目录及运行日志（兼容旧版缓存对和 train-logs）",
        "entries": (
            ("glob", ".cache/data-*.bin"),
            ("glob", ".cache/meta-*.json"),
            ("dir", ".cache/train-logs"),
            ("dir", ".cache/training"),
            ("dir", ".cache/logs"),
        ),
        "default": False,
        "backup": False,
        "large": True,
        "allow_blocked": True,
    },
    {
        "key": "config",
        "label": "配置文件（API / MCP / QQ / RAG）",
        "path": "API、MCP、QQ、RAG 配置与检测结果",
        "entries": (),  # _category_sources maps both generations via cache_layout.CONFIG.
        "default": True,
        "backup": True,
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
    """训练缓存文件名/目录名；非缓存分类扫描和复制时跳过。"""
    low = str(name or "").casefold()
    if low in TRAIN_CACHE_DIRS:
        return True
    return any(fnmatch.fnmatchcase(low, pattern) for pattern in TRAIN_CACHE_FILES)


def _file_size(path):
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def _walk_files(src_dir, base_root, allow_blocked=False):
    """递归列出目录里的真实文件，跳过链接和目录联接。"""
    out = []
    pending = [src_dir]
    while pending:
        current = pending.pop()
        try:
            names = sorted(os.listdir(current))
        except OSError:
            continue
        for name in names:
            if not allow_blocked and _blocked_name(name):
                continue
            full = os.path.join(current, name)
            if not cache_layout.safe_child(current, full):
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


# ---------------------------------------------------------------- 语义迁移辅助
def _read_json_file(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _write_json_file(path, data):
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp = path + f".tmp.{os.getpid()}.{threading.get_ident()}"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def _workspace_id_for(path):
    from webui_sessions import workspace_id
    return workspace_id(path)


def _legacy_workspace_id_for(path):
    return hashlib.sha256(os.path.abspath(path).encode("utf-8")).hexdigest()[:16]


def _old_absolute(old_root, path):
    raw = str(path or "").strip()
    if not raw:
        return ""
    return raw if os.path.isabs(raw) else os.path.abspath(
        os.path.join(old_root, os.path.expanduser(raw)))


def _old_workspace_records(old_root):
    """读取旧工程工作区注册表，兼容单工作区 workspace.json。"""
    for rel in (".cache/workspaces/agent.json", ".cache/workspaces.json",
                ".cache/workspaces/legacy.json", ".cache/workspace.json"):
        path = _join_rel(old_root, rel)
        if not cache_layout.safe_child(old_root, path):
            continue
        data = _read_json_file(path)
        if not data:
            continue
        if isinstance(data.get("workspaces"), list):
            records = []
            for item in data["workspaces"]:
                if (isinstance(item, dict) and item.get("id")
                        and item.get("path")):
                    records.append({
                        "id": str(item.get("id")),
                        "path": _old_absolute(old_root, item.get("path")),
                        "title": str(item.get("title") or "").strip(),
                        "created_at": item.get("created_at"),
                        "updated_at": item.get("updated_at"),
                    })
            if records:
                return records
        elif data.get("id") and data.get("path"):
            return [{
                "id": str(data.get("id")),
                "path": _old_absolute(old_root, data.get("path")),
                "title": str(data.get("title") or "").strip(),
                "created_at": data.get("created_at"),
                "updated_at": data.get("updated_at"),
            }]
    return []


def _old_workspace_context(old_root):
    """确定旧默认工作区、非默认工作区和旧/新 workspace_id 映射。"""
    records = _old_workspace_records(old_root)
    old_root_key = os.path.normcase(_real(old_root))
    default_dir_key = os.path.normcase(_real(
        os.path.join(old_root, ".runtime", "default_workspace")))
    default = None
    for item in records:
        try:
            key = os.path.normcase(_real(item["path"]))
        except OSError:
            continue
        if key == default_dir_key:
            default = item
            break
    if default is None:
        for item in records:
            try:
                if os.path.normcase(_real(item["path"])) == old_root_key:
                    default = item
                    break
            except OSError:
                continue
    if default is None:
        for item in records:
            if item.get("title") == "默认工作区":
                default = item
                break
    if default is None and records:
        default = records[0]

    default_ids = set()
    default_source = ""
    default_paths = set()
    if default is not None:
        default_ids.add(default["id"])
        default_source = default["path"]
        default_paths.add(os.path.normcase(_real(default["path"])))
        if os.path.normcase(_real(default["path"])) == old_root_key:
            default_ids.add(_legacy_workspace_id_for(old_root))
    else:
        default_source = _old_absolute(
            old_root, os.path.join(old_root, ".runtime", "default_workspace"))
    default_paths.add(default_dir_key)
    default_paths.add(old_root_key)
    if default_source:
        default_ids.add(_workspace_id_for(default_source))
    default_ids.add(_legacy_workspace_id_for(old_root))

    nondefault = []
    for item in records:
        if item is default:
            continue
        try:
            key = os.path.normcase(_real(item["path"]))
        except OSError:
            key = os.path.normcase(os.path.abspath(item["path"]))
        if key in default_paths:
            continue
        nondefault.append(item)

    current_default_id = _workspace_id_for(DEFAULT_WORKSPACE_DIR)
    return {
        "records": records,
        "default": default,
        "default_ids": default_ids,
        "default_source": default_source,
        "default_paths": default_paths,
        "nondefault": nondefault,
        "current_default_id": current_default_id,
    }


def _old_session_files(old_root):
    # The source is read-only. Prefer the split session if both layouts exist.
    base = Path(old_root) / ".cache"
    out = {}
    for path in sorted(glob.glob(_join_rel(old_root, ".cache/session-*.json"))):
        sid = _session_id_from_path(path)
        if not sid or not cache_layout.safe_child(old_root, path):
            continue
        data = _read_json_file(path)
        if data and data.get("id") == sid:
            out[sid] = (path, {key: data[key] for key in session_store.SUMMARY if key in data})
    for folder in session_store.folders(base):
        if (folder / "metadata.json").is_file() or (folder / ".commit").is_dir():
            out[folder.name] = (str(folder), session_store.read_metadata(folder))
    return list(out.values())


def _session_size(src):
    if os.path.isdir(src):
        return sum(_file_size(session_store.part_path(Path(src), n)) for n in session_store.PARTS)
    return _file_size(src)


def _qq_registry(root):
    for rel in ("workspaces/qq.json", "qq_workspaces.json"):
        path = Path(root) / ".cache" / rel
        if cache_layout.safe_child(root, path) and path.is_file():
            return _read_json_file(str(path)) or {}
    return {}


def _session_kind(data):
    return "agent" if data.get("kind") == "agent" else "chat"


def _session_workspace(data):
    return str(data.get("workspace_id") or "")


def _is_qq_session(data):
    return _session_workspace(data).startswith("qq-")


def _session_category(data, context):
    """返回 chat / agent_default / agent_nondefault / qq / None。"""
    wid = _session_workspace(data)
    if wid.startswith("qq-"):
        return "qq"
    if _session_kind(data) != "agent":
        return "chat"
    if not wid or wid in context["default_ids"]:
        return "agent_default"
    if any(item["id"] == wid for item in context["nondefault"]):
        return "agent_nondefault"
    return None


def _session_id_from_path(path):
    name = os.path.basename(path)
    if name.startswith("session-") and name.endswith(".json"):
        value = name[len("session-"):-len(".json")]
        if len(value) == 32 and all(c in "0123456789abcdef" for c in value.lower()):
            return value
    return ""


def _copy_session_file(src, old_root, data, overwrite):
    """按同名冲突策略复制会话；data 是可能改写 workspace_id 后的内容。"""
    sid = data["id"]
    if sid in SESSION_STORE.index and not overwrite:
        return {"files": 0, "bytes": 0, "skipped": 1, "written": False}
    sources = [Path(old_root) / ".cache" / "attachments" / sid]
    if os.path.isdir(src):
        sources.append(Path(src) / "attachments")
        full = session_store.read_parts(Path(src))
    else:
        full = _read_json_file(src)
    if not full or full.get("id") != sid:
        raise ValueError(f"迁移过程中会话已变化或不可读：{sid}")
    if "workspace_id" in data:
        full["workspace_id"] = data["workspace_id"]
    dest = SESSION_STORE.target(data)
    SESSION_STORE.save(session_store.rewrite_attachments(full, sources, dest / "attachments"))
    return {
        "files": 1,
        "bytes": _session_size(src),
        "skipped": 0,
        "written": True,
    }


def _merge_workspaces_for_migration(old_root, context, selected, overwrite):
    """把旧非默认工作区合并到当前注册表，并把旧默认工作区归到当前默认路径。"""
    from webui_sessions import (load_workspace_registry,
                                save_workspace_registry, workspace_id)
    reg = load_workspace_registry()
    workspaces = reg.get("workspaces")
    if not isinstance(workspaces, list):
        workspaces = []

    default_key = os.path.normcase(_real(DEFAULT_WORKSPACE_DIR))
    current_default = None
    kept = []
    original_count = len(workspaces)
    for item in workspaces:
        if not isinstance(item, dict) or not item.get("id") or not item.get("path"):
            continue
        try:
            key = os.path.normcase(_real(item["path"]))
        except OSError:
            key = os.path.normcase(os.path.abspath(item["path"]))
        if key in context["default_paths"] and key != default_key:
            continue
        if key == default_key:
            current_default = item
            continue
        kept.append(item)
    changed = len(kept) != original_count

    if current_default is None:
        current_default = {
            "id": context["current_default_id"],
            "path": os.path.abspath(DEFAULT_WORKSPACE_DIR),
            "title": "默认工作区",
        }
        changed = True
    else:
        changed = bool(changed or current_default.get("id") != context["current_default_id"]
                       or os.path.normcase(_real(current_default.get("path")))
                       != default_key)
        current_default["id"] = context["current_default_id"]
        current_default["path"] = os.path.abspath(DEFAULT_WORKSPACE_DIR)
        if not current_default.get("title"):
            current_default["title"] = "默认工作区"

    existing = {}
    for item in kept:
        existing[os.path.normcase(_real(item["path"]))] = item
    id_map = {}
    if "agent_nondefault" in selected:
        for item in context["nondefault"]:
            path = item["path"]
            new_id = workspace_id(path)
            try:
                key = os.path.normcase(_real(path))
            except OSError:
                key = os.path.normcase(os.path.abspath(path))
            target = existing.get(key)
            if target is None:
                target = dict(item)
                target["id"] = new_id
                target["path"] = os.path.abspath(path)
                target["title"] = item.get("title") or os.path.basename(path)
                kept.append(target)
                existing[key] = target
                changed = True
            else:
                if overwrite and item.get("title"):
                    target["title"] = item["title"]
                    changed = True
            id_map[item["id"]] = target["id"]

    for old_id in context["default_ids"]:
        id_map[old_id] = context["current_default_id"]

    workspaces = kept + [current_default]
    # 去除重复路径，保留最后的默认工作区。
    unique = {}
    for item in workspaces:
        try:
            key = os.path.normcase(_real(item["path"]))
        except OSError:
            key = os.path.normcase(os.path.abspath(item["path"]))
        unique[key] = item
    workspaces = list(unique.values())
    reg["workspaces"] = workspaces

    last = reg.get("last_agent_session")
    if not isinstance(last, dict):
        last = {}
    for old_id, new_id in id_map.items():
        if old_id == new_id:
            continue
        if old_id in last:
            if not last.get(new_id):
                last[new_id] = last[old_id]
            last.pop(old_id, None)
            changed = True
    reg["last_agent_session"] = last
    if reg.get("last_agent_workspace") not in {w.get("id") for w in workspaces}:
        reg["last_agent_workspace"] = context["current_default_id"]
        changed = True
    if changed:
        save_workspace_registry(reg)
    return reg, id_map


def _copy_migrated_sessions(old_root, context, selected, overwrite, id_map):
    stats = {"chat": {"files": 0, "bytes": 0, "skipped": 0},
             "agent_nondefault": {"files": 0, "bytes": 0, "skipped": 0},
             "agent_default": {"files": 0, "bytes": 0, "skipped": 0},
             "qq": {"files": 0, "bytes": 0, "skipped": 0}}
    for src, data in _old_session_files(old_root):
        cat = _session_category(data, context)
        if cat not in selected or cat not in stats:
            continue
        sid = data.get("id")
        if not sid:
            continue
        content = data
        if cat == "agent_default":
            content = dict(data)
            content["workspace_id"] = context["current_default_id"]
        elif cat == "agent_nondefault":
            old_wid = _session_workspace(data)
            new_wid = id_map.get(old_wid)
            if not new_wid:
                continue
            content = dict(data)
            content["workspace_id"] = new_wid
        item = _copy_session_file(src, old_root, content, bool(overwrite))
        for key in ("files", "bytes", "skipped"):
            stats[cat][key] += item.get(key, 0)
    return stats


def _scan_semantic_categories(old_root, context):
    """扫描会话、默认工作区文件、QQ 和 Agent 工作区。"""
    sessions = _old_session_files(old_root)
    counts = {key: {"count": 0, "bytes": 0}
              for key in ("chat", "agent_nondefault", "agent_default", "qq")}
    for path, data in sessions:
        cat = _session_category(data, context)
        if cat in counts:
            counts[cat]["count"] += 1
            counts[cat]["bytes"] += _session_size(path)

    default_source = context["default_source"]
    default_exists = bool(default_source and os.path.isdir(default_source))
    default_files = []
    if default_exists and os.path.normcase(_real(default_source)) != os.path.normcase(_real(old_root)):
        default_files = _walk_files(default_source, old_root, allow_blocked=True)
    elif default_exists:
        default_exists = False

    qq_state = _qq_registry(old_root)
    qq_root = str(qq_state.get("root") or "").strip()
    if not qq_root:
        qq_root = os.path.join(old_root, ".runtime", "qqbot")
    else:
        qq_root = _old_absolute(old_root, qq_root)
    qq_root = os.path.abspath(qq_root)
    qq_exists = os.path.isdir(qq_root)
    qq_files = _walk_files(qq_root, old_root, allow_blocked=True) if qq_exists else []
    qq_sessions = [data for _path, data in sessions if _is_qq_session(data)]

    return {
        "counts": counts,
        "default_source": default_source,
        "default_exists": default_exists,
        "default_count": len(default_files),
        "default_bytes": sum(_file_size(path) for path in default_files),
        "qq_root": qq_root,
        "qq_exists": qq_exists,
        "qq_count": len(qq_files) + len(qq_sessions),
        "qq_bytes": (sum(_file_size(path) for path in qq_files)
                     + sum(_session_size(path) for path, data in sessions
                           if _is_qq_session(data))),
        "nondefault_workspaces": len(context["nondefault"]),
    }



def _category_sources(root, category):
    """列出某个分类在 root 下真实存在的白名单来源。"""
    sources = []
    base = Path(root) / ".cache"
    if category["key"] == "attachments":
        # Assets may be selected independently. Stage them beside the draft
        # until the session is imported, then the store moves the directory.
        def asset(src, sid, name):
            if (session_store.SID.fullmatch(sid) and src.is_dir()
                    and cache_layout.safe_child(root, src)):
                target = SESSION_STORE.locate(sid) / name
                sources.append(("dir", str(src), _rel_path(ROOT, target)))

        for folder in session_store.folders(base):
            for name in session_store.ASSETS:
                asset(folder / name, folder.name, name)
        for folder in (base / "attachments").glob("*"):
            asset(folder, folder.name, "attachments")
        for folder in (base / "dsh_imports").glob("*"):
            asset(folder / "media", folder.name, "media")
        return sources
    if category["key"] == "config":
        for legacy, new in cache_layout.CONFIG.items():
            src = base / new
            if not src.is_file():
                src = base / legacy
            if src.is_file() and cache_layout.safe_child(root, src):
                sources.append(("file", str(src), ".cache/" + new))
        return sources
    allow_blocked = bool(category.get("allow_blocked"))
    for kind, rel in category["entries"]:
        if not cache_layout.safe_child(root, _join_rel(root, rel)):
            continue
        full = _join_rel(root, rel)
        if kind == "file":
            if (os.path.isfile(full)
                    and (allow_blocked or not _blocked_name(os.path.basename(full)))):
                sources.append(("file", full, rel))
        elif kind == "dir":
            if os.path.isdir(full):
                if rel == ".cache/training":
                    for folder in Path(full).iterdir():
                        if cache_layout.TAG.fullmatch(folder.name):
                            for name in ("data.bin", "meta.json"):
                                file = folder / name
                                if file.is_file() and cache_layout.safe_child(root, file):
                                    sources.append(("file", str(file), _rel_path(root, file)))
                elif rel in (".cache/train-logs", ".cache/logs"):
                    for file in _walk_files(full, root, allow_blocked=True):
                        if (file.endswith(".log") and cache_layout.safe_child(root, file)
                                and os.path.basename(file) != "launcher.log"):
                            sources.append(("file", file, ".cache/logs/" + _rel_path(full, file)))
                else:
                    sources.append(("dir", full, rel))
        elif kind == "glob":
            for path in sorted(glob.glob(full)):
                if not os.path.isfile(path):
                    continue
                if not allow_blocked and _blocked_name(os.path.basename(path)):
                    continue
                tag = Path(path).stem[5:]
                if cache_layout.TAG.fullmatch(tag) and cache_layout.safe_child(root, path):
                    name = "data.bin" if path.endswith(".bin") else "meta.json"
                    sources.append(("file", path, f".cache/training/{tag}/{name}"))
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
        if not _within(dest, ROOT) or not cache_layout.safe_child(ROOT, dest):
            raise ValueError(f"迁移目标路径越界：{rel}")
        plan.append({"category": category["key"], "kind": kind,
                     "src": src, "dest": dest, "rel": rel,
                     "allow_blocked": bool(category.get("allow_blocked"))})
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
    allow_blocked = bool(category.get("allow_blocked"))
    for kind, full, _rel in _category_sources(root, category):
        exists = True
        if kind == "file":
            count += 1
            total_bytes += _file_size(full)
            continue
        files = _walk_files(full, root, allow_blocked=allow_blocked)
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
    context = _old_workspace_context(old_root)
    semantic = _scan_semantic_categories(old_root, context)
    sessions = semantic["counts"]

    categories = []
    for item in CATEGORY_DEFS:
        custom = item.get("custom")
        if custom in ("chat", "agent_nondefault", "agent_default", "qq"):
            key = custom
            count = sessions[key]["count"]
            total_bytes = sessions[key]["bytes"]
            exists = count > 0
            path = item["path"]
            if key == "agent_nondefault" and semantic["nondefault_workspaces"]:
                exists = True
                path = f"{path}（{semantic['nondefault_workspaces']} 个工作区）"
            if key == "qq":
                exists = semantic["qq_exists"] or exists
                count = semantic["qq_count"]
                total_bytes = semantic["qq_bytes"]
                path = f"旧 QQ 根工作区：{semantic['qq_root']}"
        elif custom == "default_files":
            count = semantic["default_count"]
            total_bytes = semantic["default_bytes"]
            exists = semantic["default_exists"]
            path = f"旧默认工作区文件：{semantic['default_source']}"
        else:
            scanned = _scan_category(old_root, item)
            count = scanned["count"]
            total_bytes = scanned["bytes"]
            exists = scanned["exists"]
            path = item["path"]
        categories.append({
            "key": item["key"],
            "label": item["label"],
            "path": path,
            "count": count,
            "bytes": total_bytes,
            "exists": bool(exists),
            "default": bool(item.get("default")),
            "large": bool(item.get("large")),
        })
    return {
        "old_root": old_root,
        "categories": categories,
        "default_workspace": {
            "source": semantic["default_source"],
            "target": os.path.abspath(DEFAULT_WORKSPACE_DIR),
            "old_id": (context["default"].get("id") if context["default"] else ""),
            "new_id": context["current_default_id"],
        },
        "qq_root": semantic["qq_root"],
    }


# ---------------------------------------------------------------- 备份
def _backup_target_path(rel):
    return _join_rel(ROOT, rel)


def _backup_current(selected, context):
    """把当前会被覆盖的数据备份到 .runtime\\migration-backups\\<时间戳>\\。"""
    keys = {item["key"] for item in selected}
    need = any(item.get("backup") for item in selected)
    if not need:
        return ""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    base = os.path.join(MIGRATION_BACKUP_ROOT, stamp)
    index = 1
    while os.path.exists(base):
        base = os.path.join(MIGRATION_BACKUP_ROOT, f"{stamp}-{index}")
        index += 1
    os.makedirs(base, exist_ok=True)

    added = False

    def add(label, src):
        nonlocal added
        if not src or not os.path.exists(src):
            return
        dest = os.path.join(base, *str(label).split("/"))
        parent = os.path.dirname(dest)
        if parent:
            os.makedirs(parent, exist_ok=True)
        if os.path.isfile(src):
            shutil.copy2(src, dest)
        elif os.path.isdir(src):
            _copy_dir_tree(src, dest, ROOT, overwrite=True, allow_blocked=True)
        else:
            return
        added = True

    for item in selected:
        if not item.get("backup"):
            continue
        if not item.get("custom"):
            for plan in _plan_category(ROOT, item):
                add(plan["rel"], plan["src"])
    if keys & {"chat", "agent_nondefault", "agent_default", "qq"}:
        for folder in session_store.folders(CACHE_DIR):
            for name in session_store.PARTS:
                file = folder / name
                if cache_layout.safe_child(CACHE_DIR, file):
                    add(_rel_path(ROOT, file), str(file))
    if keys & {"agent_nondefault", "agent_default"}:
        add("workspaces/agent.json", WORKSPACE_FILE)
        add("workspaces/legacy.json", LEGACY_WORKSPACE_FILE)
    if "agent_default_files" in keys:
        add("default_workspace", DEFAULT_WORKSPACE_DIR)
    if "qq" in keys:
        current_qq = _qq_registry(ROOT)
        current_root = str(current_qq.get("root") or "").strip()
        if current_root and os.path.isdir(current_root):
            add("qq_root", current_root)
        add("workspaces/qq.json", cache_layout.path("workspaces/qq.json"))
    if not added:
        return ""
    return base


# ---------------------------------------------------------------- 复制
def _copy_dir_tree(src, dest, base_root, overwrite=True, allow_blocked=False):
    """合并复制目录（dirs_exist_ok=True），返回本次复制的文件数和字节数。"""
    stats = {"files": 0, "bytes": 0, "skipped": 0}

    def ignore(dir_path, names):
        blocked = set()
        rel_dir = os.path.relpath(dir_path, src)
        target_dir = dest if rel_dir == os.curdir else os.path.join(dest, rel_dir)
        for name in names:
            full = os.path.join(dir_path, name)
            if (not allow_blocked and _blocked_name(name)) or not cache_layout.safe_child(dir_path, full):
                blocked.add(name)
                continue
            target = os.path.join(target_dir, name)
            if not cache_layout.safe_child(dest, target):
                raise ValueError(f"迁移目标不能经过链接：{target}")
            if not os.path.isfile(full):
                continue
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
                           overwrite=overwrite,
                           allow_blocked=bool(item.get("allow_blocked")))
    return stats


def _add_result_stats(target, stats):
    for name in ("files", "bytes", "skipped"):
        target[name] += int(stats.get(name, 0) or 0)


def _migrate_default_files(old_root, context, overwrite, keep_source=True,
                           keep_failed=True):
    """把旧默认工作区文件合并到当前默认工作区。"""
    result = {"key": "agent_default_files", "label": "Agent 默认工作区文件",
              "files": 0, "bytes": 0, "skipped": 0, "exists": False,
              "failed_files": 0, "failed_kept": False, "source_left": False,
              "note": ""}
    source = context["default_source"]
    target = os.path.abspath(DEFAULT_WORKSPACE_DIR)
    if not source or not os.path.isdir(source):
        return result
    if os.path.normcase(_real(source)) == os.path.normcase(_real(old_root)):
        result["note"] = "旧默认工作区是旧工程根目录，为避免复制整个工程，未迁移文件。"
        return result
    if os.path.normcase(_real(source)) == os.path.normcase(_real(target)):
        result["exists"] = True
        result["note"] = "旧默认工作区和当前默认工作区是同一个目录，无需复制文件。"
        return result

    files = _walk_files(source, old_root, allow_blocked=True)
    result["exists"] = bool(files)
    result["files"] = len(files)
    result["bytes"] = sum(_file_size(path) for path in files)
    os.makedirs(target, exist_ok=True)
    from qq_workspaces import _merge_qq_tree, _prune_source_best_effort
    source_path = Path(source)
    target_path = Path(target)
    failures = _merge_qq_tree(
        source_path, target_path, "overwrite" if overwrite else "skip")
    result["failed_files"] = len(failures)
    if failures:
        result["note"] = f"{len(failures)} 个文件未迁移，按设置保留在旧默认工作区。"
    if not keep_source:
        _prune_source_best_effort(
            source_path, failures if keep_failed else [])
        result["failed_kept"] = bool(failures and keep_failed)
    result["source_left"] = os.path.isdir(source)
    return result


def _migrate_qq(old_root, overwrite):
    """导入旧 QQ 根目录文件、QQ 工作区和会话状态。"""
    result = {"key": "qq", "label": "QQ 机器人",
              "files": 0, "bytes": 0, "skipped": 0, "exists": False,
              "root": "", "note": ""}
    old_state = _qq_registry(old_root)
    old_root_dir = str(old_state.get("root") or "").strip()
    if not old_root_dir:
        old_root_dir = os.path.join(old_root, ".runtime", "qqbot")
    else:
        old_root_dir = _old_absolute(old_root, old_root_dir)
    old_root_dir = os.path.abspath(old_root_dir)

    current_file = cache_layout.path("workspaces/qq.json")
    current_state = _read_json_file(current_file) or {
        "root": os.path.join(ROOT, ".runtime", "qqbot"),
        "workspaces": {},
    }
    if not isinstance(current_state.get("workspaces"), dict):
        current_state["workspaces"] = {}
    target_root = str(current_state.get("root") or "").strip()
    if not target_root:
        target_root = os.path.join(ROOT, ".runtime", "qqbot")
    if not os.path.isabs(target_root):
        target_root = os.path.join(ROOT, target_root)
    target_root = os.path.abspath(target_root)

    if not os.path.isdir(old_root_dir):
        result["note"] = f"旧 QQ 根工作区不存在：{old_root_dir}"
    else:
        files = _walk_files(old_root_dir, old_root, allow_blocked=True)
        result["exists"] = True
        result["files"] = len(files)
        result["bytes"] = sum(_file_size(path) for path in files)
        if os.path.normcase(_real(old_root_dir)) != os.path.normcase(_real(target_root)):
            os.makedirs(target_root, exist_ok=True)
            from qq_workspaces import _merge_qq_tree
            failures = _merge_qq_tree(
                Path(old_root_dir), Path(target_root),
                "overwrite" if overwrite else "skip")
            result["failed_files"] = len(failures)

    old_workspaces = old_state.get("workspaces")
    if isinstance(old_workspaces, dict):
        current_workspaces = current_state["workspaces"]
        for wid, peer in old_workspaces.items():
            if not isinstance(peer, dict):
                continue
            if overwrite or wid not in current_workspaces:
                current_workspaces[wid] = peer
            result["exists"] = True
    current_state["root"] = target_root
    current_state["workspaces"] = current_state.get("workspaces") or {}
    _write_json_file(current_file, current_state)
    result["root"] = target_root
    return result


def run_migration(raw_path, categories=None, overwrite=True,
                  keep_default_source=True, keep_default_failed=True):
    """迁移所选分类；先备份当前会被覆盖的数据，再逐项合并复制。"""
    selected = _selected_categories(categories)
    selected_keys = {item["key"] for item in selected}
    if not MIGRATION_LOCK.acquire(blocking=False):
        raise ValueError("已有数据迁移正在进行，请等待当前迁移完成")
    try:
        old_root = _resolve_old_root(raw_path)
        context = _old_workspace_context(old_root)
        common = [item for item in selected if not item.get("custom")]
        plan = []
        for category in common:
            plan.extend(_plan_category(old_root, category))
        _validate_plan(plan)
        backup_dir = _backup_current(selected, context)

        results = {
            item["key"]: {"key": item["key"], "label": item["label"],
                          "files": 0, "bytes": 0, "skipped": 0,
                          "exists": False, "note": ""}
            for item in selected
        }
        for item in plan:
            stats = _copy_plan_item(item, bool(overwrite))
            _add_result_stats(results[item["category"]], stats)
            results[item["category"]]["exists"] = True

        id_map = {}
        if selected_keys & {"agent_nondefault", "agent_default",
                            "agent_default_files"}:
            _registry, id_map = _merge_workspaces_for_migration(
                old_root, context, selected_keys, bool(overwrite))
        session_stats = _copy_migrated_sessions(
            old_root, context, selected_keys, bool(overwrite), id_map)
        for key, stats in session_stats.items():
            if key in results:
                _add_result_stats(results[key], stats)
                results[key]["exists"] = bool(stats["files"] or stats["skipped"])

        if "agent_default_files" in selected_keys:
            default_result = _migrate_default_files(
                old_root, context, bool(overwrite),
                keep_source=bool(keep_default_source),
                keep_failed=bool(keep_default_failed))
            results["agent_default_files"].update(default_result)

        if "qq" in selected_keys:
            qq_result = _migrate_qq(old_root, bool(overwrite))
            results["qq"].update(qq_result)

        for item in results.values():
            item.setdefault("skipped", 0)
        total_files = sum(item.get("files", 0) for item in results.values())
        total_bytes = sum(item.get("bytes", 0) for item in results.values())
        return {
            "old_root": old_root,
            "backup_dir": backup_dir,
            "categories": [results[item["key"]] for item in selected],
            "total_files": total_files,
            "total_bytes": total_bytes,
            "default_workspace": {
                "source": context["default_source"],
                "target": os.path.abspath(DEFAULT_WORKSPACE_DIR),
                "new_id": context["current_default_id"],
            },
            "qq_root": results.get("qq", {}).get("root", ""),
            "restart_required": True,
        }
    finally:
        MIGRATION_LOCK.release()
