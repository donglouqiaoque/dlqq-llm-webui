"""用临时探针验证 Linux 生成器和启动器。加 --desktop 可测试当前桌面的真实托盘。"""

import errno
import hashlib
import json
import os
from pathlib import Path
import re
import select
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch


HERE = Path(__file__).resolve().parent
DESKTOP = "--desktop" in sys.argv


def tray_probe():
    """只核对继承的句柄和父进程事件。没有 HTTP 请求处理、浏览器或 MCP。"""
    listener = socket.socket(fileno=int(os.environ["DLQQ_LAUNCHER_SOCKET"], 16))
    event = int(os.environ["DLQQ_LAUNCHER_REOPEN"], 16)
    assert listener.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN)
    assert listener.getsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR)
    assert not listener.getsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT)
    assert not any(os.isatty(fd) for fd in (0, 1, 2))
    assert os.getsid(0) == os.getpid()
    assert os.environ["DLQQ_LAUNCHER_RESTART"] == "1"
    assert sys.argv[1:] == [f"--port={listener.getsockname()[1]}", "--host=127.0.0.1"]
    # 模拟后端先关闭一次本机连接。退出后必须能马上在原端口重开。
    with socket.create_connection(listener.getsockname(), timeout=2) as client:
        peer, _ = listener.accept()
        peer.close()
        assert not client.recv(1)
    events = Path("probe.jsonl")
    with events.open("a", encoding="utf-8", buffering=1) as stream:
        print(json.dumps(["start", os.getppid(), os.getpid(), listener.getsockname()]), file=stream)
        if events.read_text().count('"start"') == 1:
            return 75
        while select.select([event], [], [], 30)[0]:
            if not os.read(event, 4096):
                print('["closed"]', file=stream)
                return 0
            print('["open"]', file=stream)
    return 1


def probe():
    """临时工程的入口记录实际收到的参数，按需模拟一次迁移重启。"""
    if os.getenv("DLQQ_LAUNCHER") == "tray":
        return tray_probe()
    print(json.dumps({
        "argv": sys.argv,
        "cwd": os.getcwd(),
        "python": sys.executable,
        "safe_path": sys.flags.safe_path,
        "no_user_site": sys.flags.no_user_site,
        "env": {key: os.getenv(key) for key in (
            "PYTHONHOME", "PYTHONPATH", "PYTHONUNBUFFERED", "PYTHONIOENCODING",
            "DLQQ_LAUNCHER", "DLQQ_LAUNCHER_RESTART",
        )},
    }))
    if "--restart-once" in sys.argv:
        marker = Path(__file__).with_name("restarted")
        if not marker.exists():
            marker.touch()
            return 75
        return 23
    return 0


class LinuxStartTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="dlqq-start-")
        self.addCleanup(temp.cleanup)
        self.cwd = Path(temp.name).resolve()
        self.root = self.cwd / "测试工程 $1 'linux'"
        self.src = self.root / "script/compile_start"
        self.generator = self.src / "compile_start.sh"
        self.out = self.root / ".runtime/linux"
        self.start = self.out / "start.sh"
        self.python = self.out / "python/bin/python3"
        self.entry = self.root / "code/webui.py"
        self.src.mkdir(parents=True)
        self.entry.parent.mkdir()
        (self.entry.parent / "web").mkdir()
        for name in ("__init__.py", "linux_launcher.py", "linux_tray.py"):
            shutil.copyfile(HERE.parents[1] / "code/web" / name, self.entry.parent / "web" / name)
        # 只复制测试探针，避免在测试中导入或运行真实 WebUI。
        shutil.copyfile(__file__, self.entry)
        for name in ("compile_start.sh", "start.sh.in", "logo.ico", "logo.png"):
            shutil.copyfile(Path(__file__).with_name(name), self.src / name)

    def invoke(self, *args, status=0):
        result = subprocess.run(
            args, cwd=self.cwd, capture_output=True, text=True, timeout=10,
            env=dict(os.environ, PYTHONHOME="invalid", PYTHONPATH="invalid",
                     PYTHONDONTWRITEBYTECODE="1", DLQQ_LAUNCHER="tray"),
        )
        self.assertEqual(result.returncode, status, result.stderr)
        return result

    def generate(self, *args, status=0):
        return self.invoke("bash", self.generator, *args, status=status)

    def prepare(self):
        self.python.parent.mkdir(parents=True)
        self.python.symlink_to(sys.executable)
        self.generate()

    def test_missing_python_never_falls_back(self):
        self.generate("--check", status=1)
        self.assertFalse(self.out.exists())
        self.generate()
        for result in (self.generate("--check", status=1), self.invoke(self.start, status=1)):
            self.assertIn(str(self.python), result.stderr)

    def test_read_only_check_and_regeneration(self):
        self.prepare()
        self.generate("--check")
        shutil.copyfile(self.generator, self.start)
        self.generate("--check", status=1)
        self.assertEqual(self.start.read_bytes(), self.generator.read_bytes())
        self.generate()
        self.start.chmod(0o644)
        self.generate("--check", status=1)
        self.assertFalse(os.access(self.start, os.X_OK))
        self.generate()
        self.assertTrue(os.access(self.start, os.X_OK))
        shutil.copyfile(self.src / "logo.ico", self.out / "logo.png")
        self.generate("--check", status=1)
        self.assertEqual((self.out / "logo.png").read_bytes(), (self.src / "logo.ico").read_bytes())
        self.generate()
        self.generate("--check")
        for name in ("start.sh", "logo.ico", "logo.png"):
            source = "start.sh.in" if name == "start.sh" else name
            self.assertEqual((self.out / name).read_bytes(), (self.src / source).read_bytes())

    def test_repeat_generation_preserves_unchanged_files(self):
        self.prepare()
        files = [self.start, self.out / "logo.ico", self.out / "logo.png"]
        before = [path.stat().st_mtime_ns for path in files]
        self.generate("-ai", "nopause")
        self.assertEqual(before, [path.stat().st_mtime_ns for path in files])

    def test_reject_redirect_to_another_platform(self):
        other = self.out.with_name("win")
        other.mkdir(parents=True)
        self.out.symlink_to(other, target_is_directory=True)
        self.generate(status=1)
        self.assertEqual(list(other.iterdir()), [])

    def test_reject_output_symlink_before_writing(self):
        self.out.mkdir(parents=True)
        self.start.symlink_to(self.entry)
        self.generate(status=1)
        self.assertTrue(self.start.is_symlink())
        self.assertFalse((self.out / "logo.ico").exists())

    def test_launch_and_restart(self):
        self.prepare()
        link = self.cwd / "启动链接"
        link.symlink_to(self.start)
        args = ["--restart-once", "--port", "12345", "空 格", "$HOME", "*", ""]
        result = self.invoke(link, "--foreground", *args, status=23)
        records = [json.loads(line) for line in result.stdout.splitlines()]
        self.assertEqual(len(records), 2)
        self.assertEqual(records[0], records[1])
        record = records[0]
        self.assertEqual(record["argv"], [str(self.entry), *args, "--host=127.0.0.1"])
        self.assertEqual(record["cwd"], str(self.root))
        self.assertEqual(record["python"], str(self.python))
        self.assertTrue(record["safe_path"] and record["no_user_site"])
        self.assertEqual(record["env"], {
            "PYTHONHOME": None, "PYTHONPATH": None, "PYTHONUNBUFFERED": "1",
            "PYTHONIOENCODING": "utf-8", "DLQQ_LAUNCHER": None, "DLQQ_LAUNCHER_RESTART": "1",
        })
        self.invoke(self.start, "--foreground")

    def test_default_is_desktop_even_without_a_tty(self):
        self.prepare()
        with patch.dict(os.environ, {"DISPLAY": "", "WAYLAND_DISPLAY": ""}):
            result = self.invoke(self.start, status=1)
        self.assertIn("图形桌面", result.stderr)
        self.assertFalse(result.stdout)

    @unittest.skipUnless(DESKTOP, "需要图形会话及 --desktop")
    def test_tray_menu_reopen_restart_and_exit(self):
        self.prepare()
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        stat = self.root.stat()
        key = f"{os.getuid()}-{stat.st_dev}-{stat.st_ino}"
        identity = hashlib.sha256(key.encode()).hexdigest()[:48]
        menu = f"/org/ayatana/NotificationItem/dlw_{identity}/Menu"
        app = f"com.donglouqiaoque.dlw.instance{identity}"
        path = self.root / "probe.jsonl"

        def read():
            return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

        def wait_for(condition):
            deadline = time.monotonic() + 12
            while time.monotonic() < deadline:
                if condition():
                    return
                time.sleep(0.08)
            self.fail(f"未收到预期托盘事件，实际为 {read()}")

        def call(method, *args):
            return self.invoke("gdbus", "call", "--session", "--dest", app, "--object-path", menu,
                               "--method", "com.canonical.dbusmenu." + method, *args).stdout

        self.invoke(self.start, "--port", str(port))
        try:
            wait_for(lambda: len(read()) >= 2)
            first, second = read()[:2]
            self.assertEqual(first[1], second[1])
            self.assertNotEqual(first[2], second[2])
            self.assertEqual(first[3], ["127.0.0.1", port])
            self.assertEqual(first[3], second[3])
            with socket.socket() as other:
                other.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                with self.assertRaises(OSError) as error:
                    other.bind(("127.0.0.1", port))
                self.assertEqual(error.exception.errno, errno.EADDRINUSE)
            self.assertEqual(os.getsid(first[1]), first[1])
            for fd in (0, 1, 2):
                self.assertEqual(os.readlink(f"/proc/{first[1]}/fd/{fd}"), os.devnull)
            log = self.root / ".cache/logs/launcher" / f"launcher-{identity}.log"
            self.assertEqual(log.stat().st_mode & 0o777, 0o600)
            icon = self.invoke("gdbus", "call", "--session", "--dest", app,
                               "--object-path", menu.removesuffix("/Menu"),
                               "--method", "org.freedesktop.DBus.Properties.GetAll",
                               "org.kde.StatusNotifierItem").stdout
            self.assertIn("'IconName': <'logo'>", icon)
            self.assertIn("'IconThemePath'", icon)
            self.assertIn(str(self.out), icon)
            self.assertIn("'Status': <'Active'>", icon)
            layout = call("GetLayout", "0", "1", "['label']")
            self.assertIn(str(port), layout)
            labels = {name: index for index, name in re.findall(r"\((\d+), \{'label': <'([^']+)'>", layout)}
            for label in ("打开 WebUI", "打开日志", "打开目录", "退出"):
                self.assertIn(label, labels, layout)
            self.invoke(self.start)
            wait_for(lambda: read().count(["open"]) == 1)
            call("Event", labels["打开 WebUI"], "clicked", "<int32 0>", "0")
            wait_for(lambda: read().count(["open"]) == 2)
            call("Event", labels["退出"], "clicked", "<int32 0>", "0")
            wait_for(lambda: ["closed"] in read())
            self.assertEqual(sum(event[0] == "start" for event in read()), 2)
            with socket.socket() as sock:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                sock.bind(("127.0.0.1", port))
                sock.listen()
        finally:
            # 即使断言失败也只停止临时工程自己的探针。
            events = read()
            if events and ["closed"] not in events:
                owner = events[0][1]
                try:
                    if Path(f"/proc/{owner}/cwd").resolve(strict=True) == self.root:
                        os.kill(owner, signal.SIGTERM)
                except (FileNotFoundError, ProcessLookupError):
                    pass


if __name__ == "__main__":
    if Path(__file__).name == "webui.py":
        sys.exit(probe())
    if DESKTOP:
        sys.argv.remove("--desktop")
    unittest.main()
