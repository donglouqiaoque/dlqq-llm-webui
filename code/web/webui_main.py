# -*- coding: utf-8 -*-
r"""本地 WebUI 启动入口。

拆分后 webui.py 只负责设置模块搜索路径和调用 main()；端口绑定、
HTTP 服务和信号清理集中在这里。
"""
import argparse
import json
import os
import secrets
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import ThreadingHTTPServer

import common
from webui_state import *
from webui_runtime import stop_all
from webui_mcp import (load_ollama_url, mcp_monitor_start, mcp_start_all)
from webui_server import Handler
import qq_service
import webui_runtime
import webui_cache

RESTART_EXIT_CODE = 75
_RESTART_STATE_FILE = cache_layout.path("runtime/restart-state.json")
_RESTARTING = False
_HTTPD = None
_SERVER_HOST = "127.0.0.1"


class WebUIServer(ThreadingHTTPServer):
    """WebUI 主端口独占：端口被占用时不要静默复用。"""

    allow_reuse_address = False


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
        os.makedirs(CACHE_DIR, exist_ok=True)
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
    args = [sys.executable, "-s", "-P", os.path.join(ROOT, "code", "webui.py")]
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
    ap = argparse.ArgumentParser(description="dlqq-llm 本地 WebUI")
    ap.add_argument("--port", type=int, default=0,
                    help="端口，默认 49134；被占用时会询问新端口")
    ap.add_argument("--host", default="127.0.0.1", help="监听地址，默认只绑本机")
    ap.add_argument("--no-browser", action="store_true", help="不自动打开浏览器")
    a = ap.parse_args()

    ensure_cache_dir()
    SESSION_STORE.upgrade()
    qq_service.QQ.config = qq_service.load_qq_config()
    restart_state = _consume_restart_state()
    if restart_state:
        if not a.port:
            a.port = restart_state["port"]
        if a.host == "127.0.0.1":
            a.host = restart_state["host"]
        a.no_browser = True
        token = restart_state["token"]
    else:
        token = secrets.token_urlsafe(12)

    # JOB_HANDLE 属于 webui_runtime；通过模块赋值让 _join_job 读到新句柄。
    webui_runtime.JOB_HANDLE = webui_runtime._make_job_object()
    load_ollama_url()
    STATE["token"] = token
    want = a.port or 49134
    global _HTTPD, _SERVER_HOST
    _SERVER_HOST = a.host
    common.hide_dir(os.path.join(ROOT, ".ai_res"))
    os.makedirs(LOG_DIR, exist_ok=True)
    webui_runtime.migrate_log_layout()
    try:
        # 迁移重启时不立刻应用刚导入的清理策略，以免清掉新迁入的数据。
        if not restart_state:
            webui_cache.manage(startup=True)
    except (OSError, ValueError) as exc:
        print(f"[缓存] 已跳过本次自动清理：{exc}", flush=True)
    mcp_start_all()
    mcp_monitor_start()

    httpd, port = bind_port(a.host, want)
    _HTTPD = httpd
    STATE["port"] = port
    url = f"http://{a.host}:{port}/?t={STATE['token']}"
    print("=" * 66)
    print("  dlqq-llm WebUI")
    print("=" * 66)
    print(f"[地址] {url}")

    if os.environ.get("DLQQ_LAUNCHER") == "tray":
        print("[注意] 右键托盘图标退出，所有子进程（训练/服务）一起结束")
    else:
        print("[注意] 关掉本窗口 = 退出，所有子进程（训练/服务）一起结束")
    print("[提示] 关浏览器不影响运行，重新访问上面的地址即可")
    print("=" * 66, flush=True)

    httpd.daemon_threads = True
    if not a.no_browser:
        try:
            webbrowser.open(url)   # 先监听成功再开浏览器，避免打开时页面还没起来
        except Exception:
            pass
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n[退出] 收到 Ctrl+C")
    finally:
        try:
            qq_service.QQ.stop()
        except Exception:
            pass
        stop_all()
        print("[退出] 子进程已清理")
        if _RESTARTING:
            # 重启线程负责关闭服务、拉起新进程并以 75 退出；主线程必须
            # 等到它完成，否则进程会先以 0 退出，托盘不会识别重启。
            while True:
                time.sleep(1)


__all__ = ["main", "bind_port", "WebUIServer"]
