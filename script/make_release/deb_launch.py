"""Debian 包入口。用随包 Python 初始化普通用户的可写工程，不接触系统 Python。"""
import fcntl
import os
from pathlib import Path
import shutil
import sys
import tempfile


RUNTIME = Path(__file__).resolve().parent
APP = RUNTIME.parents[1]


def private_dir(path):
    path.mkdir(mode=0o700, exist_ok=True)
    if path.is_symlink() or path.stat().st_uid != os.getuid() or path.stat().st_mode & 0o022:
        raise ValueError(f"请使用当前用户独占的目录：{path}")
    return path


def link(target, source):
    if target.is_symlink() and target.readlink() == source:
        return
    if os.path.lexists(target):
        raise ValueError(f"保留已有文件，无法建立程序链接：{target}")
    target.symlink_to(source)


def replace_if_changed(target, content):
    if target.is_symlink():
        raise ValueError(f"拒绝替换软链接：{target}")
    if target.exists() and target.read_bytes() == content:
        return
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        new = Path(tmp) / target.name
        new.write_bytes(content)
        new.replace(target)


def setup(user):
    runtime = private_dir(private_dir(user / ".runtime") / "linux")
    for name in ("code", "web", "LICENSE", "THIRD-PARTY-NOTICES.txt", "licenses"):
        link(user / name, APP / name)
    for name in ("logo.ico", "logo.png"):
        link(runtime / name, RUNTIME / name)

    # PEP 405。基础解释器只有随包依赖，用户安装的训练包写入各自的 site-packages。
    base = RUNTIME / "python"
    env = private_dir(runtime / "python")
    link(private_dir(env / "bin") / "python3", base / "bin/python3")
    link(env / "licenses", base / "licenses")
    lib = private_dir(env / "lib")
    pyver = f"python{sys.version_info.major}.{sys.version_info.minor}"
    private_dir(private_dir(lib / pyver) / "site-packages")
    cfg = f"home = {base / 'bin'}\ninclude-system-site-packages = true\n"
    replace_if_changed(env / "pyvenv.cfg", cfg.encode())

    # 按目录首次填充。升级时不覆盖用户已修改的属性文件、样例模型或语料。
    for rel in ("properties", "model/chat_demo", "res/chat_demo"):
        dest = user / rel
        if dest.parent != user:
            private_dir(dest.parent)
        if not os.path.lexists(dest):
            with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
                new = Path(tmp) / dest.name
                shutil.copytree(APP / rel, new)
                new.rename(dest)
    start = runtime / "start.sh"
    replace_if_changed(start, (RUNTIME / "start.sh").read_bytes())
    start.chmod(0o700)
    return start


def main():
    os.umask(0o077)
    home = Path(os.environ.get("XDG_DATA_HOME", ""))
    if not home.is_absolute():
        home = Path.home() / ".local/share"
    home.mkdir(parents=True, exist_ok=True)
    user = private_dir(home.resolve() / APP.name)
    # 两次点击只串行化初始化，运行期间不占用锁。
    fd = os.open(user, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        start = setup(user)
    finally:
        os.close(fd)
    os.chdir(user)
    if sys.argv[1:] == ["--check"]:
        print(user)
        return
    os.execv(start, [str(start), *sys.argv[1:]])


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as exc:
        sys.exit(f"启动失败：{exc}")
