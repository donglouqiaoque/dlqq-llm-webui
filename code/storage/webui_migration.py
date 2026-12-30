"""跨工程迁移。0.1.0 平铺存储与当前存储共用预览、冲突和提交逻辑。"""
import copy
import hashlib
import json
import os
import re
import shutil
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from core import cache_layout as layout, common
from qq.qq_workspaces import QQWorkspaces
from storage import session_store
from storage.migration_transfer import (
    EXCLUDED, File, check_path, encode, files_under, install, prune, read_json, stamp,
)
from storage.webui_sessions import workspace_id
from web.webui_state import ROOT, SESSION_STORE, SESSION_LOCK, STATE, AGENT_INBOX, AGENT_INBOX_LOCK

MIGRATION_LOCK = threading.Lock()
MIGRATING = threading.Event()
LABELS = {
    "model": "模型权重", "res": "训练语料", "properties": "训练与微调配置（properties）",
    "chat": "对话", "agent_nondefault": "非默认工作区", "agent_default": "默认工作区",
    "qq": "QQ 机器人", "cache": "缓存文件", "config": "配置文件",
    "dlqq": ".dlqq 本地数据",
}
BULK = {"model", "res", "cache"}
WORKSPACE_FILES = {"agent_default", "qq"}
CONFIG = ("api/providers.json", "api/model_overrides.json", "api/ollama_url.txt",
          "api/api_test.json", "mcp/servers.json", "qq/bot.json", "rag/ragflow.json",
          "cli/model_overrides.json", "cache.json")
DETECTION = ("api.json", "mcp.json", "cli.json")
LOG_TYPES = ("train", "finetune", "env", "server", "chat", "sign", "rag", "cli", "qq", "launcher")
SID = session_store.SID
LEGACY_DEFAULT_DIR = Path(".runtime/default_workspace")
LEGACY_QQ_DIR = Path(".runtime/qqbot")
DEFAULT_DIR = common.runtime_dir(".") / "default_workspace"
LEGACY_VERSION = re.compile(r"^v?0\.1\.0(?:[-+].*)?$")
DLQQ_DIRS = (Path(".dlqq"), Path(".runtime/.dlqq"), common.runtime_dir(".") / ".dlqq")


def _overlap(a, b):
    return a == b or a in b.parents or b in a.parents


def _source(raw):
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("请先选择来源工程根目录")
    root = check_path(Path(raw.strip().strip('"')).expanduser())
    dest = check_path(ROOT)
    if any(part.casefold() in {".git", ".dlqq"} for part in root.parts):
        raise ValueError("请选工程或备份根目录，不能直接选择 .git 或 .dlqq 内的目录")
    backup = dest / ".ai_res/temp" in root.parents
    if _overlap(root, dest) and not backup:
        raise ValueError("来源工程与当前工程不能相同或互相包含")
    cache = check_path(root / ".cache")
    version, marker = root / "code/config/version.json", cache / "version.json"
    app = read_json(version) if version.is_file() else {}
    number = app.get("version") if isinstance(app, dict) else None
    if version.exists() and (not isinstance(number, str) or not number):
        raise ValueError("应用版本文件无效")
    if marker.exists():
        schema = read_json(marker)
        if not number or not isinstance(schema, dict) or schema.get("schema") != layout.SCHEMA:
            raise ValueError("应用版本或存储版本不受支持")
        return root, number, False
    if any((cache / folder).exists() for folder in ("sessions", "config", "workspaces", "training")):
        raise ValueError("发现分目录存储但缺少 .cache/version.json，请先完成原地升级")
    # 用户保存的旧版数据备份可能只包含 .cache 和 .runtime。
    if number and LEGACY_VERSION.fullmatch(number):
        return root, number, True
    if not number and cache.is_dir() and (
            any((cache / name).is_file() for name in (*layout.CONFIG, "workspaces.json",
                                                       "workspace.json", "qq_workspaces.json"))
            or any(SID.fullmatch(p.stem[8:]) for p in cache.glob("session-*.json"))
            or any(layout.TAG.fullmatch(p.stem[5:]) for p in cache.glob("data-*.bin"))
            or (cache / "train-logs").is_dir()):
        return root, "0.1.0（按旧版备份结构识别）", True
    raise ValueError("请选择包含当前存储版本标记或 0.1.0 平铺数据的工程根目录")


def _policy(value, key):
    if not isinstance(value, dict):
        raise ValueError(f"{key} 的迁移选项错误")
    allowed = {"mode", "conflict", "failed"}
    if key in WORKSPACE_FILES:
        allowed.add("files")
    if key == "cache":
        allowed.add("include")
    if set(value) - allowed:
        raise ValueError(f"{key} 存在不允许的迁移选项")
    mode = value.get("mode", "copy")
    conflict = value.get("conflict", "skip")
    failed = value.get("failed", "keep")
    if mode not in ("copy", "move") or conflict not in ("skip", "overwrite") or failed not in ("keep", "delete"):
        raise ValueError("未知的迁移方式或冲突规则")
    if mode != "move" and failed == "delete":
        raise ValueError("复制模式不允许删除来源文件")
    result = dict(mode=mode, conflict=conflict, failed=failed)
    if key in WORKSPACE_FILES and value.get("files") is not None:
        result["files"] = _policy(value["files"], "workspace_files")
    if key == "cache":
        include = value.get("include", ["training"])
        if not isinstance(include, list) or not include or any(
                part not in ("training", "logs", "detection") for part in include):
            raise ValueError("请选择有效的缓存分类")
        result["include"] = sorted(set(include))
    return result


def _options(options):
    if not isinstance(options, dict) or not options or set(options) - LABELS.keys():
        raise ValueError("请选择有效的迁移分类")
    return {key: _policy(options[key], key) for key in LABELS if key in options}


def _scan_options(key):
    if key in WORKSPACE_FILES:
        return _policy({"files": {}}, key)
    if key == "cache":
        return _policy({"include": ["training", "logs", "detection"]}, key)
    return _policy({}, key)


def _registry_path(root, name, legacy):
    if not legacy:
        return check_path(root / ".cache/workspaces" / (name + ".json"))
    base = root / ".cache"
    if name == "qq":
        return check_path(base / "qq_workspaces.json")
    if not (base / "workspaces.json").exists() and (base / "workspace.json").is_file():
        return check_path(base / "workspace.json")
    return check_path(base / "workspaces.json")


def _registry(root, name, legacy=False):
    path = _registry_path(root, name, legacy)
    items = [] if name == "agent" else {}
    data = read_json(path) if path.exists() else {"workspaces": items}
    if path.name == "workspace.json" and isinstance(data, dict) and data.get("id") and data.get("path"):
        last = data.get("last_session") or {}
        if not isinstance(last, dict):
            raise ValueError(f"旧工作区的会话指针无效：{path}")
        data = {"workspaces": [data], "last_chat_session": last.get("chat", ""),
                "last_agent_session": {data["id"]: last.get("agent", "")},
                "last_agent_workspace": data["id"]}
    if not isinstance(data, dict) or not isinstance(data.get("workspaces"), type(items)):
        raise ValueError(f"工作区注册表格式错误：{path}")
    if name == "agent" and not isinstance(data.get("last_agent_session", {}), dict):
        raise ValueError(f"工作区会话指针无效：{path}")
    return data


def _agent_records(root, data):
    records = {}
    for record in data["workspaces"]:
        if (not isinstance(record, dict) or not isinstance(record.get("path"), str)
                or not record["path"] or not session_store.WORKSPACE.fullmatch(str(record.get("id") or ""))):
            raise ValueError("Agent 工作区注册信息不完整")
        path = Path(os.path.abspath(root / record["path"]))
        if path in records or any(r["id"] == record["id"] for r in records.values()):
            raise ValueError("Agent 工作区路径或 ID 重复")
        records[path] = record
    return records


def _qq_root(root, data):
    raw = data.get("root") or str(common.runtime_workspace(root, "qqbot"))
    if not isinstance(raw, str):
        raise ValueError("QQ 根工作区路径无效")
    path = (root / raw).absolute()
    # 只允许独立工作区，不能把程序目录当成可移动的文件集合。
    if (path == path.parent or path == root or path in root.parents
            or any(p.casefold() in EXCLUDED for p in
                   (path.relative_to(root).parts if root in path.parents else path.parts))
            or any(_overlap(path, root / name) for name in
                   (".cache", "code", "web", "model", "res", "properties", "script",
                    DEFAULT_DIR, LEGACY_DEFAULT_DIR))):
        raise ValueError(f"QQ 根工作区不能与工程数据目录重叠：{path}")
    return check_path(path)


def _qq_sessions(data, root):
    owners, targets = {}, set()
    for wid, peer in data["workspaces"].items():
        if (not isinstance(peer, dict) or not re.fullmatch(r"qq-[a-f0-9]{32}", wid)
                or peer.get("id") != wid or not isinstance(peer.get("target"), str)
                or not isinstance(peer.get("sessions"), list)):
            raise ValueError("QQ 工作区注册信息错误")
        target = peer["target"]
        QQWorkspaces._child(root, target)
        if target.casefold() in targets:
            raise ValueError("QQ 工作区目标 ID 冲突")
        targets.add(target.casefold())
        for entry in peer["sessions"]:
            sid = entry.get("id") if isinstance(entry, dict) else None
            if not isinstance(sid, str) or not SID.fullmatch(sid) or sid in owners:
                raise ValueError("QQ 会话 ID 无效或重复")
            owners[sid] = wid
        if owners.get(peer.get("current")) != wid:
            raise ValueError("QQ 当前会话与工作区不匹配")
    return owners


def _session_files(folder, root, sid):
    if (folder / ".commit").exists() or (folder / ".writing").exists():
        raise ValueError(f"会话 {sid} 有未完成的写入，请先在对应工程中恢复")
    for name in session_store.PARTS:
        yield folder / name
    for name in session_store.ASSETS:
        yield from files_under(folder / name)
    for suffix in (".json", ".started.json", ".pending.json"):
        path = root / ".cache/runtime/agent" / (sid + suffix)
        if path.is_file():
            yield path


def _flat_session_files(root, sid, target, dest):
    """一份平铺 JSON 对应四个目标分片，只将源文件计数、清理一次。"""
    base = root / ".cache"
    yield base / f"session-{sid}.json", target / "history.json"
    for name in session_store.PARTS[1:]:
        yield None, target / name
    for source, name in ((base / "attachments" / sid, "attachments"),
                         (base / "dsh_imports" / sid / "media", "media")):
        for path in files_under(source):
            yield path, target / name / path.relative_to(source)
    for suffix in (".json", ".started.json", ".pending.json"):
        p = base / "agent_runtime" / (sid + suffix)
        if p.is_file():
            yield p, dest / ".cache/runtime/agent" / p.name


@dataclass
class Unit:
    key: str
    rule: dict
    files: list
    boundary: Path
    sid: str = ""
    wid: str = ""
    session: Path | None = None
    conflict: bool = False

    @property
    def skip(self):
        return self.conflict and self.rule["conflict"] == "skip"

    @property
    def move(self):
        return self.rule["mode"] == "move"

    @property
    def discard(self):
        return self.move and self.rule["failed"] == "delete"


class Plan:
    def __init__(self, raw, options=None):
        self.src, self.version, self.legacy = _source(raw)
        self.dst = check_path(ROOT)
        self.scan = options is None
        self.options = options if not self.scan else {key: _scan_options(key) for key in LABELS}
        self.rows = {key: dict(key=key, label=LABELS[key], default=key not in BULK and key != "dlqq",
                               count=0, bytes=0, conflicts=0, skipped=0, workspaces=0,
                               sessions=0, workspace_files=0, workspace_bytes=0, exists=False,
                               copy_bytes=0, remove=0, discard=0, parts={})
                     for key in self.options}
        self.units, self.seen = [], set()
        self.chat_ids = set()
        self.state = {}
        self._hash = hashlib.sha256()
        self._track([str(self.src), self.version, self.legacy, self.options])
        self.old_roots = {self.src}
        self._ordinary()
        if "cache" in self.rows:
            self._cache()
        if self.rows.keys() & {"chat", "agent_default", "agent_nondefault", "qq"}:
            self._sessions()
        for row in self.rows.values():
            row["exists"] = bool(row["count"] or row["workspaces"] or row["sessions"])
        self.revision = self._hash.hexdigest()

    def _track(self, values):
        self._hash.update(json.dumps(values, sort_keys=True, default=str).encode("utf-8"))

    def _add(self, unit, part=None):
        self.units.append(unit)
        row = self.rows[unit.key]
        unit.conflict |= any(item.current is not None for item in unit.files)
        self._track([unit.key, unit.sid, unit.conflict, unit.rule])
        for item in unit.files:
            self._track([item.src, item.original, item.dst, item.current])
        entries = [item for item in unit.files if item.src]
        count = len(entries)
        size = sum(item.original[0] for item in entries)
        row["count"] += count
        row["bytes"] += size
        row["conflicts"] += int(unit.conflict)
        row["sessions"] += int(bool(unit.sid))
        if part == "files":
            row["workspace_files"] += count
            row["workspace_bytes"] += size
        elif part:
            values = row["parts"].setdefault(part, {"count": 0, "bytes": 0})
            values["count"] += count
            values["bytes"] += size
        if unit.skip:
            row["skipped"] += 1
            if unit.discard:
                row["discard"] += count
        else:
            row["copy_bytes"] += size
            if unit.move:
                row["remove"] += count

    def _ordinary(self):
        if "dlqq" in self.rows:
            for relative in DLQQ_DIRS:
                folder = self.src / relative
                for path in files_under(folder):
                    if path.name.lower().endswith((".lock", ".lck")):
                        continue
                    item = File(path, self.dst / path.relative_to(self.src))
                    self._add(Unit("dlqq", self.options["dlqq"], [item], folder))
            paths = "、".join(path.as_posix() for path in DLQQ_DIRS)
            self.rows["dlqq"]["note"] = f"按原位置迁移 {paths}，跳过锁文件。请先退出相关程序。"
        for key in ("model", "res", "properties", "config"):
            if key not in self.rows:
                continue
            if self.legacy and key == "config":
                for old, new in layout.CONFIG.items():
                    if new.startswith("config/"):
                        self._flat_item(key, old, new)
                continue
            folder = self.src / (".cache/config" if key == "config" else key)
            paths = ((folder / name for name in CONFIG if (folder / name).is_file())
                     if key == "config" else files_under(folder))
            destinations = set()
            for src in paths:
                if key == "properties":
                    if src.suffix.lower() != ".properties":
                        continue
                    rel = src.relative_to(folder)
                    if len(rel.parts) == 1:
                        rel = Path("train") / rel
                    elif len(rel.parts) != 2 or rel.parts[0] not in ("train", "finetune"):
                        continue
                    dst = self.dst / "properties" / rel
                    if dst in destinations:
                        raise ValueError(f"来源工程有多个配置指向 {rel}，请先整理重名配置")
                    destinations.add(dst)
                    self._add(Unit(key, self.options[key], [File(src, dst)], folder))
                    continue
                group = [src]
                if key == "model":
                    if src.suffix == ".sha256" and src.with_suffix("").is_file():
                        continue
                    signature = src.with_name(src.name + ".sha256")
                    if signature.is_file():
                        group.append(signature)
                items = [File(p, self.dst / p.relative_to(self.src)) for p in group]
                self._add(Unit(key, self.options[key], items, folder))

    def _flat_item(self, key, old, new, part=None):
        base = self.src / ".cache"
        if (base / old).is_file():
            file = File(base / old, self.dst / ".cache" / new)
            self._add(Unit(key, self.options[key], [file], base), part)

    def _legacy_cache(self, base, rule):
        if "training" in rule["include"]:
            tags = {p.stem[5:] for pat in ("data-*.bin", "meta-*.json") for p in base.glob(pat)
                    if layout.TAG.fullmatch(p.stem[5:])}
            for tag in sorted(tags):
                pair = [base / f"data-{tag}.bin", base / f"meta-{tag}.json"]
                if not all(p.is_file() for p in pair):
                    row = self.rows["cache"]
                    row["incomplete"] = row.get("incomplete", 0) + 1
                    continue
                dest = self.dst / ".cache/training" / tag
                files = [File(pair[0], dest / "data.bin"), File(pair[1], dest / "meta.json")]
                self._add(Unit("cache", rule, files, base), "training")
        for old, new in layout.CONFIG.items():
            part = new.split("/")[0]
            if part in ("logs", "detection") and part in rule["include"]:
                self._flat_item("cache", old, new, part)
        if "logs" in rule["include"]:
            self._flat_item("cache", "launcher.log", "logs/launcher/previous.log", "logs")
            for path in files_under(base / "train-logs"):
                if path.suffix.lower() != ".log":
                    continue
                rel = path.relative_to(base / "train-logs")
                if len(rel.parts) == 1:
                    rel = Path("train") / rel
                if rel.parts[0] in LOG_TYPES:
                    self._flat_item("cache", path.relative_to(base), Path("logs") / rel, "logs")

    def _cache(self):
        base = self.src / ".cache"
        rule = self.options["cache"]
        if self.legacy:
            return self._legacy_cache(base, rule)

        def add(paths, part):
            files = [File(p, self.dst / p.relative_to(self.src)) for p in paths]
            self._add(Unit("cache", rule, files, base / part), part)

        if "training" in rule["include"]:
            for folder in sorted((base / "training").glob("*")):
                if not layout.TAG.fullmatch(folder.name) or not folder.is_dir():
                    continue
                pair = [folder / "data.bin", folder / "meta.json"]
                if all(p.is_file() for p in pair):
                    add(pair, "training")
                else:
                    row = self.rows["cache"]
                    row["incomplete"] = row.get("incomplete", 0) + 1
        if "detection" in rule["include"]:
            for name in DETECTION:
                path = base / "detection" / name
                if path.is_file():
                    add([path], "detection")
        if "logs" in rule["include"]:
            for name in LOG_TYPES:
                for path in files_under(base / "logs" / name):
                    if path.suffix.lower() == ".log" or (name == "rag" and path.name == "trace.jsonl"):
                        add([path], "logs")

    def _registries(self, name):
        source, current = _registry(self.src, name, self.legacy), _registry(self.dst, name)
        self.state[name] = (source, current)
        for root, data in ((self.src, source), (self.dst, current)):
            self._track([name, data, stamp(_registry_path(root, name, self.legacy and root == self.src))])
        return source, current

    def _workspace_files(self, key, source, dest, exclude=()):
        row = self.rows[key]
        row.update(source=str(source), target=str(dest), shared=source == dest)
        self._track([source, dest])
        if source == dest or "files" not in self.options[key]:
            return
        inside_backup = self.dst / ".ai_res/temp" in self.src.parents and self.src in source.parents
        if (_overlap(source, dest) or (_overlap(source, self.dst) and not inside_backup)
                or _overlap(dest, self.src)):
            raise ValueError("工作区与迁移目标互相包含，请检查路径")
        if not source.is_dir():
            row["note"] = "来源工作区目录不存在，可迁移注册表和会话"
            return
        if key == "qq":
            marker = source / ".dlqq-qqbot"
            if not marker.is_file() or not layout.safe_child(source, marker):
                row["note"] = "来源没有 QQ 根目录标记，仅可迁移注册表和会话"
                if not self.scan:
                    raise ValueError(row["note"])
                return
            if dest.exists() and (not dest.is_dir() or (any(dest.iterdir()) and not
                    check_path(dest / ".dlqq-qqbot").is_file())):
                raise ValueError("请先在 QQ 页面设置有效的目标根工作区")
        rule = self.options[key]["files"]
        for path in files_under(source, exclude):
            if key == "qq" and path == marker:
                continue
            item = File(path, dest / path.relative_to(source))
            self._add(Unit(key, rule, [item], source), "files")

    def _sessions(self):
        base = self.src / ".cache/sessions"
        self.agent_map, self.qq_map = {}, {}
        if self.legacy:
            self.flat = {}
            for path in sorted(base.parent.glob("session-*.json")):
                sid = path.stem[8:]
                if not SID.fullmatch(sid):
                    continue
                record = read_json(path)
                if not isinstance(record, dict) or record.get("id") != sid:
                    raise ValueError(f"旧会话 ID 与文件名不一致：{path.name}")
                kind = record.get("kind") or "chat"
                owner = str(record.get("workspace_id") or "default") if kind == "agent" else ""
                if kind not in ("chat", "agent") or not isinstance(record.get("history", []), list):
                    raise ValueError(f"旧会话格式错误：{path.name}")
                self.flat.setdefault(owner, []).append((sid, path))
        if "chat" in self.rows:
            self._scan_folder("chat", base / "chat")
            self.chat_ids = self.seen.copy()
        if self.rows.keys() & {"agent_default", "agent_nondefault", "chat"}:
            source, current = self._registries("agent")
            old, new = _agent_records(self.src, source), _agent_records(self.dst, current)
            default = common.runtime_workspace(self.src, "default_workspace")
            existing = common.runtime_workspace(self.dst, "default_workspace")
            # 旧版备份可能只保留了工作区注册表和会话，没有实际工作区目录。
            flat_default = self.src / LEGACY_DEFAULT_DIR
            if self.legacy or (flat_default in old and not default.exists()):
                default = flat_default
            default_id = new.get(existing, {}).get("id") or workspace_id(str(existing))
            defaults = {default}
            if self.legacy:
                # 备份中的绝对路径可能仍指向原安装目录。只用它识别归属，绝不沿旧路径取文件。
                defaults.update(p for p in old if p == self.src or Path(*p.parts[-2:]) == LEGACY_DEFAULT_DIR)
                self.old_roots.update(p.parent.parent for p in defaults if p != self.src)
            if "agent_default" in self.rows:
                # 嵌套注册的外部项目也不能作为默认工作区的一部分被迁入或清理。
                exclude = {p for p in old if default in p.parents}
                exclude.update(default / p.relative_to(d) for d in defaults for p in old
                               if d != self.src and d in p.parents)
                exclude.update(default / p.relative_to(existing) for p in new if existing in p.parents)
                self._workspace_files("agent_default", check_path(default), check_path(existing), exclude)
                self.agent_map["default"] = ("agent_default", default_id, existing)
                self.agent_map[workspace_id(str(default))] = ("agent_default", default_id, existing)
                if self.legacy:
                    for old_id in (workspace_id(str(self.src)),
                                   hashlib.sha256(str(self.src).encode()).hexdigest()[:16]):
                        self.agent_map[old_id] = self.agent_map["default"]
            for path, record in old.items():
                key = "agent_default" if path in defaults else "agent_nondefault"
                if key not in self.rows:
                    continue
                target = existing if key == "agent_default" else path
                if key == "agent_nondefault" and target in (existing, self.dst):
                    raise ValueError("非默认工作区与当前默认工作区重叠")
                new_id = new.get(target, {}).get("id") or workspace_id(str(target))
                self.agent_map[record["id"]] = (key, new_id, target)
                self.rows[key]["workspaces"] += 1
            for wid, (key, new_id, _) in self.agent_map.items():
                self._scan_folder(key, base / "agent" / wid, new_id)
        if "qq" in self.rows:
            source, current = self._registries("qq")
            source_root = source
            if self.legacy and isinstance(source.get("root"), str):
                saved = Path(source["root"])
                if Path(*saved.parts[-2:]) == LEGACY_QQ_DIR:
                    self.old_roots.add(saved.parent.parent)
                    source_root = dict(source, root=str(LEGACY_QQ_DIR))
            old, new = _qq_root(self.src, source_root), _qq_root(self.dst, current)
            self.qq_map = _qq_sessions(source, old)
            self.qq_existing = _qq_sessions(current, new)
            targets = {p["target"].casefold(): wid for wid, p in current["workspaces"].items()}
            self._workspace_files("qq", old, new)
            self.rows["qq"]["workspaces"] = len(source["workspaces"])
            for wid, peer in source["workspaces"].items():
                if (targets.get(peer["target"].casefold(), wid) != wid or
                        current["workspaces"].get(wid, peer)["target"] != peer["target"]):
                    raise ValueError("新旧 QQ 工作区的目标 ID 不一致")
                self._scan_folder("qq", base / "qq" / wid, wid)
                for entry in peer["sessions"]:
                    sid = entry["id"]
                    if sid not in self.seen:
                        # QQ 可以只有会话设置，尚未收到第一条消息。
                        self._session("qq", None, wid, sid)

    def _scan_folder(self, key, parent, wid=""):
        if self.legacy:
            for sid, path in self.flat.get("" if key == "chat" else parent.name, []):
                if key == "qq" and self.qq_map.get(sid) != wid:
                    raise ValueError(f"旧 QQ 会话未登记到对应工作区：{sid}")
                self._session(key, path, wid, sid)
            return
        check_path(parent)
        for folder in sorted(parent.glob("*")):
            if not SID.fullmatch(folder.name) or not folder.is_dir():
                continue
            check_path(folder)
            meta = session_store.read_metadata(folder)
            expected = "chat" if key == "chat" else "agent"
            if ((meta.get("kind") or "chat") != expected or
                    (expected == "agent" and (meta.get("workspace_id") or "default") != parent.name)):
                raise ValueError(f"会话元数据与目录不一致：{folder}")
            if key == "qq" and self.qq_map.get(folder.name) != wid:
                raise ValueError(f"QQ 会话未登记到对应工作区：{folder.name}")
            self._session(key, folder, wid, folder.name)

    def _session(self, key, folder, wid, sid):
        if sid in self.seen:
            raise ValueError(f"来源中有重复会话 ID：{sid}")
        self.seen.add(sid)
        target = SESSION_STORE.target({"id": sid, "kind": "chat" if key == "chat" else "agent",
                                       "workspace_id": wid})
        current = SESSION_STORE.index.get(sid)
        if current is not None and current != target and self.options[key]["conflict"] == "overwrite":
            raise ValueError(f"会话 {sid} 已属于其他工作区，请选择跳过冲突")
        if key == "qq" and self.qq_existing.get(sid, wid) != wid:
            raise ValueError(f"QQ 会话 ID 已属于其他聊天：{sid}")
        if SESSION_STORE.locate(sid) != target and SESSION_STORE.locate(sid).exists():
            raise ValueError(f"目标存在同 ID 的草稿，请先处理：{sid}")
        if target.exists() and current is None and any(target.iterdir()):
            raise ValueError(f"目标会话目录未登记，请先检查：{target}")
        members = {}
        if folder:
            if self.legacy:
                for src, dst in _flat_session_files(self.src, sid, target, self.dst):
                    members[dst] = File(src, dst)
            else:
                for src in _session_files(folder, self.src, sid):
                    dst = (target / src.relative_to(folder) if folder in src.parents
                           else self.dst / src.relative_to(self.src))
                    members[dst] = File(src, dst)
            if current == target:
                # 覆盖时同时替换旧附件、媒体与恢复记录，不能混用两份会话。
                for dst in _session_files(target, self.dst, sid):
                    if dst not in members:
                        members[dst] = File(None, dst)
        conflict = bool(current or (key == "qq" and sid in self.qq_existing))
        boundary = self.src / (".cache" if self.legacy else ".cache/sessions")
        self._add(Unit(key, self.options[key], list(members.values()), boundary,
                       sid, wid, target, conflict))

    def preview(self):
        return {"old_root": str(self.src), "version": self.version, "schema": "legacy" if self.legacy else layout.SCHEMA,
                "categories": list(self.rows.values()), "revision": self.revision}

    def prepare_session(self, unit):
        if self.legacy and unit.files:
            source = unit.files[0].src
            data = read_json(source)
            if data.get("id") != unit.sid:
                raise ValueError(f"旧会话 ID 已变化：{source}")
            data.update(workspace_id=unit.wid, kind="agent" if unit.wid else "chat")
            parts = session_store.split_parts(self._rebase(data, unit))
            for item in unit.files:
                if item.dst.parent == unit.session:
                    item.payload = encode(parts[item.dst.name])
                elif item.src and item.src.parent == self.src / ".cache/agent_runtime":
                    item.payload = encode(self._rebase(read_json(item.src), unit))
            return
        for item in unit.files:
            if not item.src or item.src.suffix != ".json":
                continue
            if item.src.parent.name == unit.sid or item.src.parent == self.src / ".cache/runtime/agent":
                data = read_json(item.src)
                if item.src.name == "metadata.json" and unit.wid:
                    data["workspace_id"] = unit.wid
                data = session_store.normalize_paths(data, self.src / ".cache", unit.sid,
                                                     unit.session / "attachments")
                item.payload = encode(data)

    def _rebase(self, data, unit):
        for root in self.old_roots:
            data = session_store.normalize_paths(data, root / ".cache", unit.sid,
                                                 unit.session / "attachments")
        return data

    def registry_updates(self, removed):
        # 工作区注册表是多个分类共用的文件，只改动实际选中的记录。
        updates = {}
        if "agent" in self.state:
            source, current = copy.deepcopy(self.state["agent"])
            records = _agent_records(self.dst, current)
            retained = []
            chat = source.get("last_chat_session")
            if chat in self.chat_ids:
                if not current.get("last_chat_session") or self.options["chat"]["conflict"] == "overwrite":
                    current["last_chat_session"] = chat
                if chat in removed:
                    source["last_chat_session"] = ""
            for record in source["workspaces"]:
                wid = record["id"]
                mapping = self.agent_map.get(wid)
                if not mapping:
                    retained.append(record)
                    continue
                key, new_id, path = mapping
                rule = self.options[key]
                if path not in records:
                    row = dict(record, path=str(path), id=new_id)
                    current["workspaces"].append(row)
                    records[path] = row
                elif key == "agent_nondefault" and rule["conflict"] == "overwrite":
                    records[path]["title"] = record.get("title", records[path].get("title"))
                last = source.get("last_agent_session", {}).get(wid)
                if last and any(u.sid == last and u.wid == new_id for u in self.units):
                    pointers = current.setdefault("last_agent_session", {})
                    if rule["conflict"] == "overwrite" or new_id not in pointers:
                        pointers[new_id] = last
                if last in removed:
                    source["last_agent_session"].pop(wid, None)
                remaining = any(u.sid and u.key == key and u.wid == new_id and
                                u.sid not in removed for u in self.units)
                if (key == "agent_default" or rule["mode"] == "copy" or remaining or
                        (rule["conflict"] == "skip" and any(
                            r.get("id") == new_id for r in self.state["agent"][1]["workspaces"])
                         and rule["failed"] == "keep")):
                    retained.append(record)
                else:
                    source.get("last_agent_session", {}).pop(wid, None)
                    if source.get("last_agent_workspace") == wid:
                        source["last_agent_workspace"] = ""
            source["workspaces"] = retained
            updates["agent"] = (source, current)
        if "qq" in self.state:
            source, current = copy.deepcopy(self.state["qq"])
            current["root"] = self.rows["qq"]["target"]
            replace = self.options["qq"]["conflict"] == "overwrite"
            for wid, peer in list(source["workspaces"].items()):
                existing = current["workspaces"].get(wid)
                if not existing:
                    current["workspaces"][wid] = copy.deepcopy(peer)
                elif replace or any(s["id"] not in self.qq_existing for s in peer["sessions"]):
                    # 保留目标独有会话；同一个聊天中的会话编号必须唯一。
                    by_id = {s["id"]: s for s in existing["sessions"]}
                    used = {s.setdefault("number", i) for i, s in enumerate(existing["sessions"], 1)}
                    next_no = max(existing.get("next_number", 1), max(used, default=0) + 1)
                    for i, entry in enumerate(peer["sessions"], 1):
                        sid = entry["id"]
                        if sid in by_id:
                            if replace:
                                by_id[sid].update(entry, number=by_id[sid]["number"])
                            continue
                        number = entry.get("number", i)
                        if number in used:
                            number = next_no
                        used.add(number)
                        next_no = max(number + 1, next_no)
                        existing["sessions"].append(dict(entry, number=number))
                    existing["next_number"] = next_no
                    if replace:
                        for name in ("title", "display_name", "current"):
                            if name in peer:
                                existing[name] = peer[name]
                remaining = [s for s in peer["sessions"] if s["id"] not in removed]
                if not remaining:
                    del source["workspaces"][wid]
                elif len(remaining) != len(peer["sessions"]):
                    for index, entry in enumerate(peer["sessions"], 1):
                        entry.setdefault("number", index)
                    peer.setdefault("next_number", len(peer["sessions"]) + 1)
                    peer["sessions"] = remaining
                    if peer["current"] in removed:
                        peer["current"] = remaining[0]["id"]
            updates["qq"] = (source, current)
        return updates

    def _registry_files(self, updates, index):
        root = (self.src, self.dst)[index]
        items = []
        for name, pair in updates.items():
            if pair[index] == self.state[name][index]:
                continue
            legacy = self.legacy and index == 0
            path = _registry_path(root, name, legacy)
            data = pair[index]
            if path.name == "workspace.json":
                # 单工作区旧版保留工作区本身，只清理对应会话指针。
                data = copy.deepcopy(self.state[name][0]["workspaces"][0])
                data["last_session"] = dict(data.get("last_session") or {},
                    chat=pair[index]["last_chat_session"],
                    agent=pair[index]["last_agent_session"].get(data["id"], ""))
            item = File(None, path, encode(data))
            if _registry(root, name, legacy) != self.state[name][index]:
                raise ValueError(f"注册表已变化，请重新扫描：{path}")
            items.append(item)
        return items

    def _backup(self, files, base):
        for item in files:
            if not item.current:
                continue
            item.check()
            if self.dst in item.dst.parents:
                rel = item.dst.relative_to(self.dst)
            else:
                rel = Path("external-qq") / item.dst.relative_to(self.rows["qq"]["target"])
            dest = check_path(base / rel)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item.dst, dest)
            if dest.stat().st_size != item.current[0]:
                raise OSError(f"备份不完整：{item.dst}")

    def check_space(self):
        # 临时文件和目标同卷，备份位于当前工程所在卷。
        needed = {}
        def reserve(folder, size):
            while not folder.exists():
                folder = folder.parent
            dev = folder.stat().st_dev
            row = needed.setdefault(dev, [folder, 0])
            row[1] += size
        for unit in self.units:
            if unit.skip:
                continue
            for item in unit.files:
                if item.original:
                    reserve(item.dst.parent, item.original[0])
                if unit.key not in BULK and item.current:
                    reserve(self.dst, item.current[0])
        for folder, size in needed.values():
            if shutil.disk_usage(folder).free < size:
                raise ValueError(f"目标磁盘空间不足（含暂存及备份）：{folder}")

    def execute(self):
        self.check_space()
        backup = self.dst / ".cache/backups/migration" / (
            time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:8])
        registers = self._registry_files(self.registry_updates(set()), 1)
        self._backup(registers, backup)
        for unit in self.units:
            if not unit.skip and unit.key not in BULK:
                self._backup(unit.files, backup)

        if "qq" in self.rows and self.rows["qq"]["workspace_files"]:
            QQWorkspaces._ensure_root(Path(self.rows["qq"]["target"]))

        pending, issues = [], []
        for row in self.rows.values():
            row.update(written=0, written_bytes=0, deleted=0, failed=0, retained=0, delete_failed=0)
        for unit in self.units:
            row = self.rows[unit.key]
            if unit.skip:
                if unit.discard:
                    pending.append(unit)
                else:
                    row["retained"] += sum(bool(item.src) for item in unit.files)
                continue
            if unit.session:
                self.prepare_session(unit)
            try:
                install(unit.files, unit.move)
            except OSError as exc:
                # 注册表不能指向未成功写入的会话，失败时整批保留来源。
                if unit.sid:
                    raise ValueError(f"写入会话失败，尚未清理来源：{exc}") from exc
                row["failed"] += 1
                issues.append(str(exc))
                if unit.discard:
                    pending.append(unit)
                else:
                    row["retained"] += len(unit.files)
                continue
            if unit.session and unit.files:
                SESSION_STORE.index[unit.sid] = unit.session
            if unit.move:
                for item in unit.files:
                    item.current = stamp(check_path(item.dst))
                    if (item.src or item.payload is not None) and item.current is None:
                        raise ValueError(f"目标文件缺失，已停止清理：{item.dst}")
            for item in unit.files:
                item.payload = None  # 大会话转换后的 JSON 只保留到本组提交完成。
            row["written"] += sum(bool(item.src) for item in unit.files)
            row["written_bytes"] += sum(item.original[0] for item in unit.files if item.src)
            if unit.move:
                pending.append(unit)
        # 最后提交工作区索引。目标提交或检查失败，绝不执行来源清理。
        install(registers)
        for name, (source, _) in self.state.items():
            if _registry(self.src, name, self.legacy) != source:
                raise ValueError("来源工作区信息在迁移期间发生变化，已保留来源文件")
        removed = set()
        for unit in pending:
            if unit.sid and unit.files:
                source_dir = unit.files[0].src.parent
                expected = {item.src for item in unit.files if item.src}
                if self.legacy:
                    changed = {p for p, _ in _flat_session_files(self.src, unit.sid, unit.session, self.dst)
                               if p} != expected
                else:
                    changed = (set(_session_files(source_dir, self.src, unit.sid)) != expected
                               or any(p not in expected for p in files_under(source_dir)))
                if changed:
                    issues.append(f"会话目录有额外文件，保留来源：{source_dir}")
                    self.rows[unit.key]["retained"] += len(expected)
                    continue
            count, left = prune(unit.files, unit.boundary)
            row = self.rows[unit.key]
            row["deleted"] += count
            row["delete_failed"] += len(left)
            issues.extend(f"未清理来源：{path}" for path in left)
            if unit.sid and not left:
                removed.add(unit.sid)
        source_changes = self._registry_files(self.registry_updates(removed), 0)
        if source_changes:
            for item in source_changes:
                target = check_path(backup / "source" / item.dst.relative_to(self.src))
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(item.dst, target)
            install(source_changes)
        return {**self.preview(), "backup_dir": str(backup) if backup.exists() else "",
                "issues": issues[:30], "issue_count": len(issues),
                "total_files": sum(r["written"] for r in self.rows.values()),
                "total_bytes": sum(r["written_bytes"] for r in self.rows.values()),
                "total_deleted": sum(r["deleted"] for r in self.rows.values())}


def scan_migration(raw):
    root, version, legacy = _source(raw)
    try:
        return Plan(raw).preview()
    except (ValueError, OSError):
        # 独立显示损坏或无法访问的分类，避免阻塞其他可迁移的数据。
        rows = []
        for key, label in LABELS.items():
            try:
                rows.append(Plan(raw, {key: _scan_options(key)}).rows[key])
            except (ValueError, OSError) as exc:
                rows.append(dict(key=key, label=label, error=str(exc), exists=False,
                                 bytes=0, count=0, parts={}))
        return {"old_root": str(root), "version": version, "schema": "legacy" if legacy else layout.SCHEMA,
                "categories": rows}


def preview_migration(raw, options):
    plan = Plan(raw, _options(options))
    if not any(row["exists"] for row in plan.rows.values()):
        raise ValueError("所选分类没有可迁移的数据")
    plan.check_space()
    return plan.preview()


def run_migration(raw, options, revision, confirm):
    options = _options(options)
    if not MIGRATION_LOCK.acquire(blocking=False):
        raise ValueError("正在执行其他迁移或缓存操作")
    try:
        from qq import qq_service
        if any(STATE.get(key) and STATE[key].alive()
               for key in ("train", "finetune", "server", "env_install")):
            raise ValueError("请先停止训练、微调、桥接服务或环境安装")
        if qq_service.QQ.status()["running"] or qq_service.QQ._active:
            raise ValueError("请先停止 QQ 机器人并等待消息处理结束")
        with AGENT_INBOX_LOCK:
            if AGENT_INBOX:
                raise ValueError("请等待 Agent 会话结束后再迁移")
        with SESSION_LOCK:
            plan = Plan(raw, options)
            if revision != plan.revision or not any(row["exists"] for row in plan.rows.values()):
                raise ValueError("迁移范围已变化，请重新扫描并确认")
            rules = list(options.values()) + [o["files"] for o in options.values() if "files" in o]
            expected = ("删除" if any(r["failed"] == "delete" for r in rules) else
                        "移动" if any(r["mode"] == "move" for r in rules) else "迁移")
            if confirm != expected:
                raise ValueError(f"请输入“{expected}”确认迁移")
            return plan.execute()
    finally:
        MIGRATION_LOCK.release()
