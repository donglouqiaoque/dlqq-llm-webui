# -*- coding: utf-8 -*-
r"""WebUI 共享路径、锁和运行时状态。

拆分子模块后，路径、锁、SSE Hub 和少量跨模块状态集中在
这里，避免各模块各自复制常量造成不一致。
"""
import os
import queue
import threading
import time

from core import cache_layout, common
from storage.session_store import SessionStore

ROOT = common.find_root()
# 工作进程均以绝对脚本路径启动。不要依赖当前目录或用户的 PYTHONPATH。
CODE_DIR = os.path.join(ROOT, "code")
WEBUI_SCRIPT = os.path.join(ROOT, common.ROOT_MARKER)
TRAIN_SCRIPT = os.path.join(CODE_DIR, "training", "train.py")
FINETUNE_SCRIPT = os.path.join(CODE_DIR, "finetuning", "finetune.py")
CHAT_WORKER_SCRIPT = os.path.join(CODE_DIR, "chat", "chat_worker.py")
BRIDGE_SCRIPT = os.path.join(CODE_DIR, "bridge", "http_server.py")
ENV_INSTALL_SCRIPT = os.path.join(CODE_DIR, "core", "env_install.py")
SIGN_SCRIPT = os.path.join(CODE_DIR, "local_model", "model_signature.py")

WEB_DIR = os.path.join(ROOT, "web")
RUNTIME_DIR = common.runtime_dir(ROOT)
LOGO_PATH = str(RUNTIME_DIR / "logo.ico")
LOGO_PNG_PATH = str(RUNTIME_DIR / "logo.png")
CACHE_DIR = str(cache_layout.ROOT)
DEFAULT_WORKSPACE_DIR = str(common.runtime_workspace(ROOT, "default_workspace"))
LOG_DIR = cache_layout.path("logs")
# 每个页面一个独立日志环境，禁止把所有页面的日志平铺在一个目录里再按名字猜。
TRAIN_LOG_DIR = os.path.join(LOG_DIR, "train")
FINETUNE_LOG_DIR = os.path.join(LOG_DIR, "finetune")
ENV_LOG_DIR = os.path.join(LOG_DIR, "env")
SERVER_LOG_DIR = os.path.join(LOG_DIR, "server")
CHAT_LOG_DIR = os.path.join(LOG_DIR, "chat")
SIGN_LOG_DIR = os.path.join(LOG_DIR, "sign")
LOG_SUBDIRS = (TRAIN_LOG_DIR, FINETUNE_LOG_DIR, ENV_LOG_DIR, SERVER_LOG_DIR, CHAT_LOG_DIR,
               SIGN_LOG_DIR)
OLLAMA_URL_FILE = cache_layout.config("ollama_url.txt")
MCP_CONFIG_FILE = cache_layout.config("mcp_servers.json")
MCP_STATUS_FILE = cache_layout.config("mcp_status.json")
MCP_LOCK = threading.Lock()
MCP_STATUS_LOCK = threading.RLock()
OPENAI_CONFIG_FILE = cache_layout.config("openai_apis.json")
OPENAI_STATUS_FILE = cache_layout.config("openai_status.json")
OPENAI_MODEL_OVERRIDES_FILE = cache_layout.config("openai_model_overrides.json")
WORKSPACE_FILE = cache_layout.path("workspaces/agent.json")
LEGACY_WORKSPACE_FILE = cache_layout.path("workspaces/legacy.json")
SESSION_STORE = SessionStore(CACHE_DIR)
SESSION_LOCK = SESSION_STORE.lock

# 输入区粘贴/选择的文本文件先落到 .cache，再把绝对路径追加到用户消息末尾。
ATTACHMENT_EXTS = (".txt", ".md")
ATTACHMENT_MAX_BYTES = 1024 * 1024

# DSH 会话导入：媒体单独存放，会话 JSON 只保存 URL。
DSH_IMPORT_MAX_ZIP = 320 * 1024 * 1024
DSH_MEDIA_PREFIX = "/session-media/"

# Agent 运行时 sidecar：仿 DSH 的 checkpoint。
AGENT_RUNTIME_DIR = cache_layout.path("runtime/agent")
# 正在运行的 Agent 会话收件箱：插话在步骤边界注入。
AGENT_INBOX = {}
AGENT_INBOX_LOCK = threading.Lock()

STATE = {"token": "", "started": time.time(), "train": None, "finetune": None, "server": None}


def ensure_cache_dir():
    os.makedirs(CACHE_DIR, exist_ok=True)
    common.hide_dir(CACHE_DIR)


def _canonical_path(path):
    return os.path.abspath(os.path.expanduser(str(path or ROOT)))


class Hub:
    """SSE 广播：每个客户端一个队列，往所有队列推同一条事件。"""

    def __init__(self):
        self.clients = []
        self.lock = threading.Lock()

    def add(self):
        q = queue.Queue(maxsize=2000)
        with self.lock:
            self.clients.append(q)
        return q

    def drop(self, q):
        with self.lock:
            if q in self.clients:
                self.clients.remove(q)

    def push(self, event, data):
        with self.lock:
            clients = list(self.clients)
        for q in clients:
            try:
                q.put_nowait((event, data))
            except queue.Full:
                pass


HUB = Hub()

