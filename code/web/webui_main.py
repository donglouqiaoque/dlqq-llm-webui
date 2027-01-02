# -*- coding: utf-8 -*-
r"""本地 WebUI 启动入口。

拆分后 webui.py 只负责设置模块搜索路径和调用 main()；端口绑定、
HTTP 服务和信号清理集中在这里。
"""
import argparse
import json
import os
import re
import secrets
import socket
import stat
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import ThreadingHTTPServer

from core import cache_layout, common
from qq import qq_service
from storage import webui_cache
from tools.webui_mcp import load_ollama_url, mcp_monitor_start, mcp_start_all, mcp_stop_all
from web import webui_runtime
from web.webui_runtime import stop_all
from web.webui_server import Handler
from web.webui_state import (
    DEFAULT_WORKSPACE_DIR, LOG_DIR, ROOT, SESSION_STORE, STATE, WEBUI_SCRIPT, ensure_cache_dir,
)

RESTART_EXIT_CODE = 75
_RESTART_STATE_FILE = cache_layout.path("runtime/restart-state.json")
_RESTARTING = False
_HTTPD = None
_SERVER_HOST = "127.0.0.1"


class _TrayClosed(Exception):
    """Linux 托盘关闭写端后，转入 WebUI 的正常退出清理。"""


class WebUIServer(ThreadingHTTPServer):
    """WebUI 主端口独占：端口被占用时不要静默复用。"""

    allow_reuse_address = False
    reopen_event = None
    browser_url = ""

    def reopen_requested(self):
        if self.reopen_event is None or _RESTARTING:
            return False
        if os.name != "nt":
            try:
                if not os.read(self.reopen_event, 4096):
                    raise _TrayClosed
                return True
            except BlockingIOError:
                return False
        import _winapi
        return _winapi.WaitForSingleObject(self.reopen_event, 0) == _winapi.WAIT_OBJECT_0

    def service_actions(self):
        # 只打开当前后端自己的地址，启动期间收到的通知由自动复位事件保留。
        if self.reopen_requested():
            threading.Thread(target=_open_browser, args=(self.browser_url,),
                             name="webui-reopen", daemon=True).start()

    def server_close(self):
        super().server_close()
        if self.reopen_event is not None:
            if os.name == "nt":
                import _winapi
                _winapi.CloseHandle(self.reopen_event)
            else:
                os.close(self.reopen_event)
            self.reopen_event = None


def _open_browser(url):
    try:
        webbrowser.open(url)
    except (OSError, webbrowser.Error) as exc:
        print(f"[浏览器] 无法打开页面：{exc}", flush=True)


def _launcher_server():
    """接管托盘已经独占绑定的监听套接字。交接出错时禁止另选端口。"""
    global _RESTART_STATE_FILE
    if os.environ.get("DLQQ_LAUNCHER") != "tray" or (os.name != "nt" and not sys.platform.startswith("linux")):
        return None
    raw_socket = os.environ.pop("DLQQ_LAUNCHER_SOCKET", "")
    raw_event = os.environ.pop("DLQQ_LAUNCHER_REOPEN", "")
    file_id = os.environ.pop("DLQQ_LAUNCHER_ID", "")
    if not (raw_socket or raw_event or file_id):
        return None  # 旧版启动器没有传递句柄
    if not (raw_socket and raw_event and re.fullmatch(r"[0-9a-f]{48}", file_id)):
        raise RuntimeError("启动器传入的监听信息不完整")

    event = int(raw_event, 16)
    fd = int(raw_socket, 16)
    if os.name != "nt" and (min(event, fd) < 3 or event == fd or not stat.S_ISFIFO(os.fstat(event).st_mode)):
        raise RuntimeError("启动器未提供有效的唤起管道")
    listener = None
    try:
        if os.name == "nt":
            os.set_handle_inheritable(event, False)
        else:
            os.set_inheritable(event, False)
            os.set_blocking(event, False)
        listener = socket.socket(fileno=fd)
        listener.set_inheritable(False)
        address = listener.getsockname()
        if (listener.family != socket.AF_INET or address[0] != "127.0.0.1"
                or not listener.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN)):
            raise RuntimeError("启动器未提供有效的本机监听端口")
        httpd = WebUIServer(address, Handler, bind_and_activate=False)
        httpd.socket.close()
        httpd.socket = listener
        httpd.server_name, httpd.server_port = address
        httpd.reopen_event = event
        _RESTART_STATE_FILE = cache_layout.path(f"runtime/restart-state-{file_id}.json")
        return httpd
    except (OSError, RuntimeError, ValueError, OverflowError):
        if listener is not None:
            listener.close()
        if os.name == "nt":
            import _winapi
            _winapi.CloseHandle(event)
        else:
            os.close(event)
        raise


def _consume_restart_state():
    """读取并删除一次性的重启状态（端口和 token 保持不变）。"""
    path = _RESTART_STATE_FILE
    try:
        age = time.time() - os.path.getmtime(path)
        if age > 120:
            os.remove(path)
            return None
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        os.remove(path)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    token = str(data.get("token") or "").strip()
    try:
        port = int(data.get("port") or 0)
    except (TypeError, ValueError):
        port = 0
    host = str(data.get("host") or "").strip()
    if not token or not (1 <= port <= 65535):
        return None
    return {"token": token, "port": port,
            "host": host or "127.0.0.1"}


def _write_restart_state():
    token = str(STATE.get("token") or "").strip()
    port = int(STATE.get("port") or 0)
    if not token or not (1 <= port <= 65535):
        return False
    data = {"token": token, "port": port, "host": _SERVER_HOST}
    path = _RESTART_STATE_FILE
    tmp = path + f".tmp.{os.getpid()}"
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        return True
    except OSError:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass
        return False


def _spawn_direct_replacement():
    """直接运行或旧版托盘入口时，用脱离父进程的新进程接管。"""
    if os.environ.get("DLQQ_LAUNCHER_RESTART") == "1":
        return
    args = [sys.executable, "-s", "-P", WEBUI_SCRIPT]
    args.extend(sys.argv[1:])
    flags = 0
    flags |= getattr(subprocess, "DETACHED_PROCESS", 0)
    flags |= getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    try:
        subprocess.Popen(
            args, cwd=ROOT, env=os.environ.copy(),
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, close_fds=True,
            creationflags=flags)
    except OSError:
        pass


def _restart_worker(delay=0.8):
    time.sleep(delay)
    try:
        _write_restart_state()
        print("[重启] 数据迁移完成，正在重启 WebUI…", flush=True)
        try:
            qq_service.QQ.stop()
        except Exception:
            pass
        try:
            stop_all()
        except Exception:
            pass
        try:
            if _HTTPD is not None:
                _HTTPD.shutdown()
                _HTTPD.server_close()
        except Exception:
            pass
        _spawn_direct_replacement()
    finally:
        os._exit(RESTART_EXIT_CODE)


def schedule_restart():
    """请求在响应发送后重启后端；重复调用只执行一次。"""
    global _RESTARTING
    if _RESTARTING:
        return
    _RESTARTING = True
    threading.Thread(target=_restart_worker, name="webui-restart",
                     daemon=True).start()


def bind_port(host, want):
    """绑定 WebUI 端口；被占用时询问新端口，直接回车退出。"""
    while True:
        try:
            return WebUIServer((host, want), Handler), want
        except OSError as e:
            print(f"[错误] 端口 {want} 被占用：{e}")
            if not sys.stdin or not sys.stdin.isatty():
                print("[错误] 当前不是交互终端，无法询问新端口；"
                      "请用 --port 指定空闲端口，或关掉占用该端口的程序。")
                sys.exit(1)
            try:
                ans = input("       直接回车退出；或输入新的端口号：").strip()
            except (EOFError, KeyboardInterrupt):
                print("\n[退出] 已取消启动。")
                sys.exit(1)
            if not ans:
                print("[退出] 已取消启动。")
                sys.exit(0)
            try:
                n = int(ans)
                if not (1 <= n <= 65535):
                    raise ValueError
            except ValueError:
                print(f"[错误] 端口号不合法：{ans}（应为 1–65535）")
                continue
            want = n


def main():
    global _HTTPD, _SERVER_HOST
    ap = argparse.ArgumentParser(description="dlqq-llm 本地 WebUI")
    ap.add_argument("--port", type=int, default=0,
                    help="端口，默认 49134；被占用时会询问新端口")
    ap.add_argument("--host", default="127.0.0.1", help="监听地址，默认只绑本机")
    ap.add_argument("--no-browser", action="store_true", help="不自动打开浏览器")
    a = ap.parse_args()

    # 先确认监听成功，再执行数据升级、缓存清理和 MCP 等启动工作。
    httpd = _launcher_server()
    restart_state = _consume_restart_state()
    if httpd is not None:
        a.host, port = httpd.server_address
    else:
        if restart_state:
            if not a.port:
                a.port = restart_state["port"]
            if a.host == "127.0.0.1":
                a.host = restart_state["host"]
        httpd, port = bind_port(a.host, a.port or 49134)
    # 旧页面只能接回原地址。若改用了其他端口，就按全新启动处理。
    if restart_state and (restart_state["host"], restart_state["port"]) != (a.host, port):
        restart_state = None
    _HTTPD = httpd
    _SERVER_HOST = a.host
    STATE["port"] = port
    if restart_state:
        a.no_browser = True
        STATE["token"] = restart_state["token"]
    else:
        STATE["token"] = secrets.token_urlsafe(12)

    ensure_cache_dir()
    SESSION_STORE.upgrade()
    qq_service.QQ.config = qq_service.load_qq_config()
    # JOB_HANDLE 属于 webui_runtime；通过模块赋值让 _join_job 读到新句柄。
    webui_runtime.JOB_HANDLE = webui_runtime._make_job_object()
    load_ollama_url()
    common.hide_dir(os.path.join(ROOT, ".ai_res"))
    os.makedirs(LOG_DIR, exist_ok=True)
    webui_runtime.migrate_log_layout()
    try:
        # 迁移重启时不立刻应用刚导入的清理策略，以免清掉新迁入的数据。
        if not restart_state:
            webui_cache.manage(startup=True)
    except (OSError, ValueError) as exc:
        print(f"[缓存] 已跳过本次自动清理：{exc}", flush=True)
    # 内置 STDIO 在浏览器加载工作区注册表之前就需要有效的工作目录。
    os.makedirs(DEFAULT_WORKSPACE_DIR, exist_ok=True)
    mcp_start_all()
    mcp_monitor_start()

    url = f"http://{a.host}:{port}/?t={STATE['token']}"
    httpd.browser_url = url
    print("=" * 66)
    print("  dlqq-llm WebUI")
    print("=" * 66)
    linux_tray = os.name != "nt" and httpd.reopen_event is not None
    if linux_tray:
        print(f"[地址] http://{a.host}:{port}/")
    else:
        print(f"[地址] {url}")

    if os.environ.get("DLQQ_LAUNCHER") == "tray":
        print("[注意] 右键托盘图标退出，所有子进程（训练/服务）一起结束")
    else:
        print("[注意] 关掉本窗口 = 退出，所有子进程（训练/服务）一起结束")
    if linux_tray:
        print("[提示] 关闭浏览器不影响运行，可从托盘选择「打开 WebUI」")
    else:
        print("[提示] 关浏览器不影响运行，重新访问上面的地址即可")
    print("=" * 66, flush=True)

    httpd.daemon_threads = True
    try:
        if httpd.reopen_requested() or not a.no_browser:
            _open_browser(url)
        httpd.serve_forever()
    except _TrayClosed:
        print("\n[退出] 托盘已关闭")
    except KeyboardInterrupt:
        print("\n[退出] 收到 Ctrl+C")
    finally:
        if not _RESTARTING:
            httpd.server_close()
        try:
            qq_service.QQ.stop()
        except Exception:
            pass
        mcp_stop_all()
        stop_all()
        print("[退出] 子进程已清理")
        if _RESTARTING:
            # 重启线程负责关闭服务、拉起新进程并以 75 退出；主线程必须
            # 等到它完成，否则进程会先以 0 退出，托盘不会识别重启。
            while True:
                time.sleep(1)


__all__ = ["main", "bind_port", "WebUIServer"]
