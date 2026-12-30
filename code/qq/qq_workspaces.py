# -*- coding: utf-8 -*-
r"""QQ 工作区注册表。路径由根目录和 QQ ID 派生，会话标识不随目录移动。"""
import copy
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import tempfile
import threading
import uuid

from core import cache_layout, common
from web.webui_state import ROOT

CHAT_KINDS = {"group": "群聊", "c2c": "私聊", "channel": "频道"}
QQ_HISTORY_DEFAULT_COUNT = 50
QQ_HISTORY_DEFAULT_BYTES = 16 * 1024
QQ_SESSION_FIELDS = (
    "allowed_models", "reply_mode", "reply_threshold",
    "history_count", "history_bytes", "show_mode", "show_reply",
    "show_tools", "show_tools_error", "show_think", "show_inject",
)


def _qq_history_size(item):
    if not isinstance(item, dict):
        return 0
    text = str(item.get("text") or "")
    quote = item.get("quote") if isinstance(item.get("quote"), dict) else {}
    text += str(quote.get("text") or "")
    return len(text.encode("utf-8"))


def _trim_qq_history(messages, count=QQ_HISTORY_DEFAULT_COUNT,
                     size=QQ_HISTORY_DEFAULT_BYTES):
    try:
        count = max(1, int(count))
    except (TypeError, ValueError):
        count = QQ_HISTORY_DEFAULT_COUNT
    try:
        size = max(1, int(size))
    except (TypeError, ValueError):
        size = QQ_HISTORY_DEFAULT_BYTES
    out = list(messages or [])[-count:]
    while len(out) > 1 and sum(_qq_history_size(item) for item in out) > size:
        out.pop(0)
    return out



def _merge_qq_tree(src, dest, mode, failures=None):
    """把旧根目录合并到新根目录；skip 保留目标同名文件。

    返回未能移动的源路径列表。覆盖模式下的类型冲突或复制错误也不中断
    整体迁移，而是记为失败，交由 keep_failed 决定是否留在旧目录。
    """
    if failures is None:
        failures = []
    for entry in list(src.iterdir()):
        target = dest / entry.name
        try:
            if entry.is_symlink():
                if target.exists() or target.is_symlink():
                    if mode == "skip":
                        failures.append(entry)
                        continue
                    if target.is_dir() and not target.is_symlink():
                        failures.append(entry)
                        continue
                    target.unlink()
                target.symlink_to(os.readlink(entry),
                                   target_is_directory=entry.is_dir())
            elif entry.is_dir():
                if target.exists() and not target.is_dir():
                    failures.append(entry)
                    continue
                target.mkdir(exist_ok=True)
                _merge_qq_tree(entry, target, mode, failures)
            elif entry.is_file():
                if target.exists() and target.is_dir():
                    failures.append(entry)
                    continue
                if target.exists() and mode == "skip":
                    failures.append(entry)
                    continue
                shutil.copy2(entry, target)
        except OSError:
            failures.append(entry)
    return failures


def _prune_source_best_effort(source, keep_paths):
    """删除旧目录中已成功复制的部分，保留失败路径；不强制处理锁定文件。"""
    keep = set(keep_paths)

    def prune(path):
        if path in keep:
            return True
        try:
            if path.is_symlink() or path.is_file():
                path.unlink()
                return False
            if path.is_dir():
                retained = False
                for child in list(path.iterdir()):
                    retained = prune(child) or retained
                if not retained:
                    path.rmdir()
                return retained
        except OSError:
            return True
        return False

    prune(source)


class QQWorkspaces:
    def __init__(self):
        self.lock = threading.RLock()
        self.file = Path(cache_layout.path("workspaces/qq.json"))
        self.state = None
        self.initial_model = ""
        self.initial_thinking = "default"
        self.use_default = False

    def initialise_models(self, initial_model, legacy_model, load_history,
                          initial_thinking="default", use_default=False):
        """旧树没有 model。优先恢复该会话实际请求过的模型，再使用初始选择。"""
        with self.lock:
            self.initial_model = initial_model
            self.initial_thinking = initial_thinking or "default"
            self.use_default = bool(use_default)
            state = self._load()
            missing = [(p["id"], i, s["id"]) for p in state["workspaces"].values()
                       for i, s in enumerate(p["sessions"]) if not s.get("model")]
            if not missing:
                return
            data = copy.deepcopy(state)
            for wid, index, sid in missing:
                history = load_history(sid) or {}
                data["workspaces"][wid]["sessions"][index]["model"] = (
                    history.get("last_request_model") or legacy_model or initial_model)
            if data != state:
                self._save(data)

    def _load(self):
        if self.state is None:
            try:
                self.state = json.loads(self.file.read_text(encoding="utf-8"))
            except FileNotFoundError:
                self.state = {"root": str(common.runtime_workspace(ROOT, "qqbot").resolve()),
                              "workspaces": {}}
        return self.state

    def _save(self, data):
        self.file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.file.with_suffix(".tmp")
        with tmp.open("w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.file)
        self.state = data

    @staticmethod
    def _child(root, target):
        if (not re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9_.-]*", target) or target.endswith(".")
                or PureWindowsPath(target).is_reserved()):
            raise ValueError("QQ ID 不能用作工作区目录名")
        child = Path(root, target)
        if child.resolve() != child or Path(root).resolve() != Path(root):
            raise ValueError("QQ 工作区路径不能经过链接或重定向目录")
        return child

    @staticmethod
    def _ensure_root(path):
        if path != path.resolve() or path == path.parent:
            raise ValueError("QQ 根工作区路径无效")
        path.mkdir(parents=True, exist_ok=True)
        marker = path / ".dlqq-qqbot"
        if not marker.is_file():
            if any(path.iterdir()):
                raise ValueError("QQ 根工作区必须使用空目录或已有的 QQ 根目录")
            marker.write_text("dlqq-qqbot\n", encoding="ascii")

    @staticmethod
    def _ensure_forced_root(path):
        """强制迁移时把任意目录登记为 QQ 根工作区。"""
        if path != path.resolve() or path == path.parent:
            raise ValueError("QQ 根工作区路径无效")
        path.mkdir(parents=True, exist_ok=True)
        if not path.is_dir():
            raise ValueError("目标路径不是目录")
        marker = path / ".dlqq-qqbot"
        if not marker.is_file():
            marker.write_text("dlqq-qqbot\n", encoding="ascii")

    def route(self, kind, target, command=None, display_name=None):
        """编号由会话追加顺序决定；切换仅接受本工作区内的编号。"""
        if kind not in CHAT_KINDS:
            raise ValueError("未知 QQ 聊天类型")
        with self.lock:
            state = self._load()
            path = self._child(state["root"], target)
            self._ensure_root(path.parent)
            key = hashlib.md5(f"qq:{kind}:{target}".encode()).hexdigest()
            wid = "qq-" + key
            peers = state["workspaces"]
            display_name = display_name.strip()[:80] if isinstance(display_name, str) else ""
            if wid in peers and command is None and (
                    not display_name or display_name == peers[wid].get("display_name")):
                path.mkdir(exist_ok=True)
                return wid, peers[wid]["current"], None
            data = copy.deepcopy(state)
            peers = data["workspaces"]
            if wid not in peers:
                if any(p["target"].casefold() == target.casefold() for p in peers.values()):
                    raise ValueError("该 ID 的目录已经归属于另一个 QQ 聊天")
                peers[wid] = {
                    "id": wid, "kind": kind, "target": target,
                    "sessions": [{"id": key, "title": "会话 1",
                                  "model": self.initial_model,
                                  "thinking": self.initial_thinking if self.use_default else "default"}],
                    "current": key}
                path.mkdir(exist_ok=True)
            peer = peers[wid]
            if display_name:
                peer["display_name"] = display_name
            sessions = peer["sessions"]
            answer = None
            if command is not None:
                verb, _, arg = command.strip().partition(" ")
                if not verb or verb == "list":
                    answer = "\n".join(
                        f"{s.get('number', i)}. {s['title']}" + ("（当前）" if s["id"] == peer["current"] else "")
                        for i, s in enumerate(sessions, 1))
                    answer += "\n/session new [名称] 新建；/session <编号> 切换"
                elif verb == "new":
                    number = peer.get("next_number", len(sessions) + 1)
                    parent = next(s for s in sessions if s["id"] == peer["current"])
                    model = self.initial_model if self.use_default else (
                        parent.get("model") or self.initial_model)
                    thinking = (self.initial_thinking if self.use_default else
                                parent.get("thinking") or "default")
                    item = {"id": uuid.uuid4().hex, "number": number,
                            "model": model,
                            "thinking": thinking,
                            "title": arg.strip()[:80] or f"会话 {number}"}
                    for key in QQ_SESSION_FIELDS:
                        if key in parent:
                            item[key] = copy.deepcopy(parent[key])
                    sessions.append(item)
                    peer["next_number"] = number + 1
                    peer["current"] = item["id"]
                    answer = f"已新建并切换到 {number}. {item['title']}"
                else:
                    number = arg.strip() if verb == "use" else command.strip()
                    selected = next((s for i, s in enumerate(sessions, 1)
                                     if str(s.get("number", i)) == number), None)
                    if selected is None:
                        answer = "会话编号无效，发送 /session 查看本聊天的会话"
                    else:
                        peer["current"] = selected["id"]
                        answer = f"当前会话：{number}. {selected['title']}"
            if data != state:
                self._save(data)
            return wid, peer["current"], answer

    def _view(self, root, peer):
        kind = CHAT_KINDS[peer["kind"]]
        title = peer.get("alias") or peer.get("display_name") or ("未命名" + kind)
        view = dict(peer, title=title, path=str(self._child(root, peer["target"])))
        view["sessions"] = [
            {key: value for key, value in session.items() if key != "messages"}
            for session in peer.get("sessions") or []
        ]
        return view

    def observe_name(self, kind, target, name, create):
        """收包时更新资料，不改变当前会话；重复或空名称不覆盖已知值。"""
        name = name.strip()[:80] if isinstance(name, str) else ""
        with self.lock:
            state = self._load()
            key = hashlib.md5(f"qq:{kind}:{target}".encode()).hexdigest()
            wid = "qq-" + key
            peer = state["workspaces"].get(wid)
            if peer is None:
                if not create:
                    return False, None
                self.route(kind, target, display_name=name)
            elif name and peer.get("display_name") != name:
                data = copy.deepcopy(state)
                data["workspaces"][wid]["display_name"] = name
                self._save(data)
            else:
                return True, None
            data = self._load()
            return True, self._view(data["root"], data["workspaces"][wid])

    def rename(self, wid, title):
        with self.lock:
            data = copy.deepcopy(self._load())
            if wid not in data["workspaces"]:
                raise ValueError("QQ 工作区不存在")
            data["workspaces"][wid]["alias"] = str(title or "").strip()[:80]
            self._save(data)

    def snapshot(self):
        with self.lock:
            data = self._load()
            return {"root": data["root"], "workspaces": [
                self._view(data["root"], p)
                for p in data["workspaces"].values()]}

    def edit_session(self, wid, sid, action, body):
        with self.lock:
            data = copy.deepcopy(self._load())
            peer = data["workspaces"].get(wid)
            sessions = peer["sessions"] if peer else []
            item = next((s for s in sessions if s["id"] == sid), None)
            if item is None:
                raise ValueError("此工作区没有该会话")
            if action == "rename":
                title = str(body.get("title") or "").strip()
                if not 1 <= len(title) <= 80:
                    raise ValueError("会话名称长度须为 1 至 80 个字符")
                item["title"] = title
            elif action == "model":
                item["model"] = body["model"]
                item["thinking"] = body["thinking"]
            elif action == "allowed_models":
                allowed = body.get("models")
                if not isinstance(allowed, list):
                    raise ValueError("模型列表格式错误")
                allowed = list(dict.fromkeys(
                    str(m).strip() for m in allowed if str(m).strip()))
                item["allowed_models"] = allowed
                if allowed and item.get("model") not in allowed:
                    item["model"] = allowed[0]
                    item["thinking"] = "default"
            elif action == "delete":
                if sid == peer["current"]:
                    raise ValueError("不能删除机器人当前使用的会话")
                workspace_title = self._view(data["root"], peer)["title"]
                if (body.get("confirm_workspace") != workspace_title or
                        body.get("confirm_name") != item["title"]):
                    raise ValueError("工作区或会话名称已变化，请刷新后重新确认")
                # 老记录的编号是数组位置。删除前固定编号，避免原指令切到别的会话。
                for i, s in enumerate(sessions, 1):
                    s.setdefault("number", i)
                peer.setdefault("next_number", len(sessions) + 1)
                sessions.remove(item)
                data.setdefault("pending_deletes", []).append(sid)
            else:
                raise ValueError("未知会话操作")
            self._save(data)

    def pending_deletes(self):
        with self.lock:
            return list(self._load().get("pending_deletes", []))

    def session_settings(self, wid, sid):
        with self.lock:
            sessions = self._load()["workspaces"][wid]["sessions"]
            for session in sessions:
                if session["id"] == sid:
                    return session.get("model") or "", session.get("thinking") or "default"
            raise ValueError("此工作区没有该会话")

    def session_config(self, wid, sid):
        with self.lock:
            sessions = self._load()["workspaces"][wid]["sessions"]
            for session in sessions:
                if session["id"] == sid:
                    return {key: copy.deepcopy(session.get(key))
                            for key in ("model", "thinking", *QQ_SESSION_FIELDS)}
            raise ValueError("此工作区没有该会话")

    def update_session_config(self, wid, sid, values):
        with self.lock:
            data = copy.deepcopy(self._load())
            session = next((s for s in data["workspaces"][wid]["sessions"]
                            if s["id"] == sid), None)
            if session is None:
                raise ValueError("此工作区没有该会话")
            for key in QQ_SESSION_FIELDS:
                if key in values:
                    session[key] = copy.deepcopy(values[key])
            if "history_count" in values or "history_bytes" in values:
                session["messages"] = _trim_qq_history(
                    session.get("messages") or [],
                    session.get("history_count", QQ_HISTORY_DEFAULT_COUNT),
                    session.get("history_bytes", QQ_HISTORY_DEFAULT_BYTES))
            self._save(data)

    def qq_messages(self, wid, sid):
        with self.lock:
            session = next((s for s in self._load()["workspaces"][wid]["sessions"]
                            if s["id"] == sid), None)
            if session is None:
                raise ValueError("此工作区没有该会话")
            return copy.deepcopy(session.get("messages") or [])

    def append_qq_message(self, wid, sid, item):
        with self.lock:
            data = copy.deepcopy(self._load())
            session = next((s for s in data["workspaces"][wid]["sessions"]
                            if s["id"] == sid), None)
            if session is None:
                raise ValueError("此工作区没有该会话")
            messages = list(session.get("messages") or [])
            messages.append(copy.deepcopy(item))
            session["messages"] = _trim_qq_history(
                messages,
                session.get("history_count", QQ_HISTORY_DEFAULT_COUNT),
                session.get("history_bytes", QQ_HISTORY_DEFAULT_BYTES))
            self._save(data)
            return copy.deepcopy(session["messages"])

    def clear_qq_messages(self, wid, sid):
        with self.lock:
            data = copy.deepcopy(self._load())
            session = next((s for s in data["workspaces"][wid]["sessions"]
                            if s["id"] == sid), None)
            if session is None:
                raise ValueError("此工作区没有该会话")
            session["messages"] = []
            self._save(data)


    def finish_delete(self, sid):
        with self.lock:
            data = copy.deepcopy(self._load())
            data["pending_deletes"].remove(sid)
            self._save(data)

    def manages_session(self, sid):
        with self.lock:
            return any(s["id"] == sid for peer in self._load()["workspaces"].values()
                       for s in peer["sessions"])

    def prepare(self):
        with self.lock:
            self._ensure_root(Path(self._load()["root"]))

    def workspace(self, wid):
        with self.lock:
            data = self._load()
            peer = data["workspaces"].get(wid)
            if peer:
                view = self._view(data["root"], peer)
                return {key: view[key] for key in ("id", "title", "path")}

    def owns(self, wid, sid):
        with self.lock:
            peer = self._load()["workspaces"].get(wid)
            return bool(peer and any(s["id"] == sid for s in peer["sessions"]))

    def move_root(self, raw, mode="overwrite", force=False, keep_source=True,
                  keep_failed=True):
        with self.lock:
            data = self._load()
            src = Path(data["root"])
            if not isinstance(raw, str) or not raw.strip():
                raise ValueError("请输入 QQ 根工作区路径")
            mode = str(mode or "overwrite").strip().lower()
            force = bool(force)
            keep_source = bool(keep_source)
            keep_failed = bool(keep_failed)
            if mode not in ("none", "overwrite", "skip"):
                raise ValueError("未知的 QQ 工作区移动方式")
            dest = Path(ROOT, raw.strip()).resolve()
            if dest == src:
                return {"failed_files": 0, "failed_kept": False,
                        "source_left": src.exists()}
            if dest in src.parents or src in dest.parents or dest == dest.parent:
                raise ValueError("新旧根目录不能互相包含")
            if not src.exists() and data["workspaces"]:
                raise ValueError("原根工作区缺失，无法迁移")

            if mode == "none":
                # 只切换登记路径，不复制、不删除任何文件。
                if force:
                    self._ensure_forced_root(dest)
                else:
                    self._ensure_root(dest)
                self._save(dict(data, root=str(dest)))
                return {"failed_files": 0, "failed_kept": False,
                        "source_left": src.exists()}

            if src.exists():
                self._ensure_root(src)
                for peer in data["workspaces"].values():
                    self._child(src, peer["target"])
            dest.parent.mkdir(parents=True, exist_ok=True)
            # 先把目标旧内容和源目录合并到临时目录，再整体替换目标。
            # 这样合并/跳过模式都不会在失败时留下半迁移的新根目录。
            with tempfile.TemporaryDirectory(prefix=".qq-move-", dir=dest.parent) as tmp:
                staged = Path(tmp, "root")
                if dest.exists():
                    if not dest.is_dir():
                        raise ValueError("目标路径不是目录")
                    if force:
                        shutil.copytree(dest, staged, symlinks=True)
                        self._ensure_forced_root(staged)
                    else:
                        self._ensure_root(dest)
                        shutil.copytree(dest, staged, symlinks=True)
                else:
                    self._ensure_root(staged)
                if src.exists():
                    failures = _merge_qq_tree(src, staged, mode)
                else:
                    failures = []
                had_dest = dest.exists()
                backup = Path(tmp, "old-dest")
                if had_dest:
                    dest.rename(backup)
                try:
                    staged.rename(dest)
                    try:
                        self._save(dict(data, root=str(dest)))
                    except OSError:
                        try:
                            shutil.rmtree(dest)
                        except OSError:
                            pass
                        if had_dest:
                            backup.rename(dest)
                        raise
                except Exception:
                    if had_dest and not dest.exists():
                        backup.rename(dest)
                    raise
            # 旧目录删除采用尽力而为：删除失败就保留，不强制、不报错。
            # keep_failed 只决定未移动成功的文件是否留在旧目录。
            if src.exists() and not keep_source:
                _prune_source_best_effort(
                    src, failures if keep_failed else [])
            return {
                "failed_files": len(failures),
                "failed_kept": bool(failures and (keep_source or keep_failed)),
                "source_left": src.exists(),
            }


QQ_SPACES = QQWorkspaces()
