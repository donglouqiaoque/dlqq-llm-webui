"""Linux 托盘进程。桌面通过 GApplication 唤起同一用户工程的实例。"""
import argparse
import hashlib
import os
from pathlib import Path
import signal
import socket
import stat
import subprocess
import sys
import traceback

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from web.linux_tray import Desktop


def listen(port, prompt):
    """整个会话（含迁移重启）保持同一监听套接字。"""
    while True:
        if 1 <= port <= 65535:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            try:
                # Linux 允许上次退出残留的 TIME_WAIT，仍拒绝同一地址的第二个监听者。
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                sock.bind(("127.0.0.1", port))
                sock.listen(socket.SOMAXCONN)
                return sock
            except OSError as exc:
                sock.close()
                message = f"端口 {port} 无法使用（{exc.strerror}）。"
        else:
            message = "端口号无效。"
        answer = prompt(message + "\n请输入 1 到 65535 之间的空闲端口，留空退出。", port=True)
        if not answer:
            return None
        port = int(answer) if answer.isascii() and answer.isdecimal() and len(answer) <= 5 else -1


def private_log(path):
    for directory in (path.parents[2], path.parents[1], path.parent):
        directory.mkdir(mode=0o700, exist_ok=True)
        if directory.is_symlink():
            raise ValueError(f"启动日志目录不能是软链接：{directory}")
    fd = os.open(path, os.O_CREAT | os.O_WRONLY | os.O_APPEND | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1:
            raise ValueError(f"启动日志必须是当前用户独占的普通文件：{path}")
        os.fchmod(fd, 0o600)
        return os.fdopen(fd, "a", encoding="utf-8", buffering=1)
    except BaseException:
        os.close(fd)
        raise


class Session:
    def __init__(self, root, args):
        self.root = root
        self.runtime = root / ".runtime/linux"
        info = root.stat()
        key = f"{os.getuid()}-{info.st_dev}-{info.st_ino}"
        self.identity = hashlib.sha256(key.encode()).hexdigest()[:48]
        self.log_path = root / ".cache/logs/launcher" / f"launcher-{self.identity}.log"
        self.args = args
        self.listener = self.child = self.log = None
        self.reader = self.writer = None

    def prepare(self, prompt):
        parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
        parser.add_argument("--port", default="49134", nargs="?", const="")
        parsed, self.args = parser.parse_known_args(self.args)
        raw = parsed.port
        self.port = int(raw) if raw.isascii() and raw.isdecimal() and len(raw) <= 5 else -1
        self.listener = listen(self.port or 49134, prompt)
        if self.listener is None:
            return False
        self.port = self.listener.getsockname()[1]
        self.log = private_log(self.log_path)
        self.reader, self.writer = os.pipe2(os.O_NONBLOCK | os.O_CLOEXEC)
        return True

    def reopen(self):
        if self.writer is not None:
            try:
                os.write(self.writer, b"O")
            except BlockingIOError:
                pass  # 已有唤起请求等待后端处理。

    def start(self):
        fd = self.listener.fileno()
        env = dict(os.environ, DLQQ_LAUNCHER="tray", DLQQ_LAUNCHER_RESTART="1",
                   DLQQ_LAUNCHER_ID=self.identity, DLQQ_LAUNCHER_SOCKET=f"{fd:x}",
                   DLQQ_LAUNCHER_REOPEN=f"{self.reader:x}")
        print(f"[启动] DLQQ WebUI · 127.0.0.1:{self.port}", file=self.log)
        self.child = subprocess.Popen(
            [str(self.runtime / "python/bin/python3"), "-s", "-P", "-B", str(self.root / "code/webui.py"),
             *self.args, f"--port={self.port}", "--host=127.0.0.1"],
            cwd=self.root, env=env, pass_fds=(fd, self.reader), start_new_session=True,
            stdin=subprocess.DEVNULL, stdout=self.log, stderr=subprocess.STDOUT)

    @staticmethod
    def _signal_group(child, sig):
        try:
            os.killpg(child.pid, sig)
        except ProcessLookupError:
            pass

    def poll(self):
        if self.child is not None:
            status = self.child.poll()
            if status is None:
                return True
            self._signal_group(self.child, signal.SIGTERM)
            self.child = None
            if status == 0:
                return False
            if status != 75:
                raise RuntimeError(f"WebUI 已停止（退出码 {status}）。\n启动日志：{self.log_path}")
        self.start()
        return True

    def close(self):
        # 关闭唯一写端，请后端在 HTTP 循环内完成 QQ、MCP 和任务清理。
        for fd in (self.writer, self.reader):
            if fd is not None:
                os.close(fd)
        self.writer = self.reader = None
        if self.listener is not None:
            self.listener.close()
        if self.child is not None:
            try:
                self.child.wait(timeout=8)
            except subprocess.TimeoutExpired:
                self._signal_group(self.child, signal.SIGTERM)
                try:
                    self.child.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    self._signal_group(self.child, signal.SIGKILL)
                    self.child.wait()
            self._signal_group(self.child, signal.SIGTERM)
            self.child = None
        if self.log is not None:
            self.log.close()


def main():
    if not (os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY")):
        sys.exit("未连接图形桌面。如需在无桌面的环境运行，请显式使用 --foreground。")
    os.umask(0o077)
    # 单线程阶段脱离调用终端。GTK 与 D-Bus 必须在 fork 之后才初始化。
    if os.fork():
        return 0
    os.setsid()
    with open(os.devnull, "r+b") as null:
        for fd in (0, 1, 2):
            os.dup2(null.fileno(), fd)
    session = Session(Path.cwd(), sys.argv[1:])
    desktop = None
    try:
        desktop = Desktop()
        return desktop.run(session)
    except Exception as exc:
        if session.log is not None:
            traceback.print_exc(file=session.log)
        if desktop is not None and desktop.app:
            desktop.message(str(exc))
        else:
            try:
                subprocess.run(["notify-send", "DLQQ WebUI 启动失败", str(exc)], timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                pass
        return 1
    finally:
        session.close()


if __name__ == "__main__":
    sys.exit(main())
