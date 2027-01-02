"""对实际生成的 .deb 做隔离检查，不安装、不启动 WebUI 或 MCP。"""
import os
from pathlib import Path
import runpy
import subprocess
import sys
import sysconfig
from zipfile import ZipFile
from zipimport import zipimporter


HERE = Path(__file__).resolve().parent
BUILD = HERE.parent / "make_runtime"
FLAGS = ("-I", "-B", "-X", "utf8")


def check(ok, message):
    if not ok:
        raise ValueError(message)


def offline(event, args):
    """导入实际入口时禁止写用户数据、联网或启动任何服务进程。"""
    if event == "open" and args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND):
        raise ValueError(f"离线导入试图写入文件：{args[0]}")
    if event in {"socket.connect", "socket.bind", "socket.getaddrinfo", "subprocess.Popen",
                 "os.system", "os.mkdir", "os.remove", "os.rmdir", "os.rename"}:
        raise ValueError(f"离线导入发生意外操作：{event}")


def verify_package(package, work, name, version, arch, with_mcp):
    print("[验包] 检查实际 deb 内容、启动器和全新用户目录", flush=True)
    for field, value in (("Package", name), ("Version", version), ("Architecture", arch)):
        actual = subprocess.check_output(["dpkg-deb", "-f", package, field], text=True).strip()
        check(actual == value, f"deb 字段 {field} 不符：{actual}")
    dest = work / "extracted"
    subprocess.run(["dpkg-deb", "-x", package, dest], check=True)
    app = dest / "opt" / name
    runtime = app / ".runtime/linux"
    python = runtime / "python/bin/python3"
    check((runtime / "without-mcp").exists() == (not with_mcp), "内置 MCP 标记与构建选项不符")
    forbidden = {".cache", ".dlqq", ".git", ".env", ".ai_res", "__pycache__", "default_workspace", "qqbot"}
    for path in dest.rglob("*"):
        check(path.name not in forbidden and path.suffix not in (".pyc", ".pyo"), f"意外的打包文件：{path}")
        if path.is_symlink():
            check(path.resolve(strict=True).is_relative_to(app), f"发行链接指向包外：{path}")
        else:
            check(not path.stat().st_mode & 0o6022, f"发行权限错误：{path}")
    for path in (app / "model", app / "res"):
        check([x.name for x in path.iterdir()] == ["chat_demo"], f"意外的样例目录：{path}")
    for entry in (python, runtime / "start.sh", dest / "usr/bin" / name):
        check(os.access(entry, os.X_OK), f"入口不可执行：{entry}")
    desktop = (dest / "usr/share/applications" / f"{name}.desktop").read_text(encoding="utf-8").splitlines()
    check("Terminal=false" in desktop and f"Exec={name}" in desktop, "桌面入口必须直接启动托盘")
    dependencies = subprocess.check_output(["dpkg-deb", "-f", package, "Depends"], text=True)
    check("libayatana-appindicator3-1" in dependencies, "缺少系统托盘依赖")
    for file in ("linux_launcher.py", "linux_tray.py"):
        check((app / "code/web" / file).is_file(), f"缺少托盘模块：{file}")
    if with_mcp:
        jar = runtime / "dlqq_mcp_server.jar"
        check(jar.read_bytes() == (HERE.parents[1] / ".runtime/linux" / jar.name).read_bytes(),
              "包内 MCP JAR 与构建输入不一致")
        subprocess.run([runtime / "java/bin/java", "-XX:-UsePerfData", "--dry-run",
                        "-Dfile.encoding=UTF-8", "-jar", jar, "-json"], check=True)
    subprocess.run([python, *FLAGS, "-m", "pip", "--isolated", "--no-cache-dir",
                    "--disable-pip-version-check", "check"], check=True)
    subprocess.run([python, *FLAGS, HERE / "check_deb.py", "payload", app], check=True)
    subprocess.run([python, *FLAGS, BUILD / "check_workflows.py", app], check=True)

    # XDG_DATA_HOME 必须为绝对路径。缺失或相对路径都应回到个人主目录。
    launch = [dest / "usr/bin" / name, "--check"]
    home = work / "测试用户's home"
    env = dict(os.environ, HOME=str(home), PYTHONHOME="invalid", PYTHONPATH="invalid")
    env.pop("XDG_DATA_HOME", None)
    fallback = home / ".local/share" / name
    for setting in (None, "relative"):
        if setting:
            env["XDG_DATA_HOME"] = setting
        result = subprocess.check_output(launch, cwd=work, env=env, text=True)
        check(result.strip() == str(fallback) and fallback.is_dir(), "默认用户目录错误")

    # 从包内用户入口完成初始化，验证再次执行不会重写用户已编辑的文件。
    user = home / "data" / name
    env["XDG_DATA_HOME"] = str(user.parent)
    result = subprocess.check_output(launch, cwd=work, env=env, text=True)
    check(result.strip() == str(user) and user.stat().st_mode & 0o077 == 0, "自定义用户目录或权限错误")
    start = user / ".runtime/linux/start.sh"
    check(start.read_bytes() == (runtime / "start.sh").read_bytes() and os.access(start, os.X_OK),
          "个人目录启动脚本与安装包不一致")
    edits = {}
    for rel in ("properties/train/chat_demo.properties", "model/chat_demo/meta.json", "res/chat_demo/chat_demo.jsonl"):
        path = user / rel
        original = (app / rel).read_bytes()
        check(path.read_bytes() == original and not path.samefile(app / rel), f"首次运行未复制文件：{rel}")
        edits[path] = original + b"\n "
        path.write_bytes(edits[path])
    subprocess.run(launch, cwd=work, env=env, check=True, stdout=subprocess.PIPE)
    for path, expected in edits.items():
        check(path.read_bytes() == expected, f"再次运行覆盖了已有文件：{path}")
    exe = user / ".runtime/linux/python/bin/python3"
    subprocess.run([exe, *FLAGS, HERE / "check_deb.py", "user", app], cwd=user, env=env, check=True)
    for folder, entry in (("train", "training/train.py"), ("finetune", "finetuning/finetune.py")):
        for config in sorted((user / "properties" / folder).glob("*.properties")):
            subprocess.run([exe, *FLAGS, "code/" + entry, "--config", config, "--check-config"],
                           cwd=user, env=env, check=True, stdout=subprocess.PIPE)
    subprocess.run([exe, *FLAGS, "code/local_model/model_signature.py", "--mode", "verify",
                    "--file", "model/chat_demo/model.safetensors", "--quiet"], cwd=user, env=env, check=True)
    for root in (user, fallback):
        check(not (root / ".cache").exists(), "离线验证不应写入缓存")
        for relative in ("dlqq_mcp_server.jar", "java", "libs", ".dlqq"):
            check(not os.path.lexists(root / ".runtime/linux" / relative),
                  f"初始化不应在用户目录创建服务器文件：{relative}")
    print("[验包] 默认和自定义个人目录、二次初始化、配置检查与模型签名通过")


def verify_user(app):
    sys.addaudithook(offline)
    user = Path.cwd()
    prefix = user / ".runtime/linux/python"
    check(Path(sys.prefix) == prefix and Path(sys.base_prefix) == app / ".runtime/linux/python",
          "用户解释器没有使用包内 CPython")
    purelib = Path(sysconfig.get_path("purelib"))
    check(purelib.is_relative_to(prefix) and os.access(purelib, os.W_OK), "训练依赖安装位置不可写")
    check((prefix / "licenses/runtime-constraints.txt").is_file(), "用户环境缺少安装约束")
    # 训练等子进程会解析软链接，再从物理路径导入 common。
    sys.path.insert(0, str(app / "code"))
    from core import common, cache_layout
    from web import webui_credits
    from tools import mcp_builtin, webui_mcp
    check(common.find_root() == str(user) and cache_layout.ROOT == user / ".cache", "用户数据目录错误")
    check(common.resolve_python(user)[0] == str(prefix / "bin/python3"), "工作进程解释器错误")
    for folder in ("default_workspace", "qqbot"):
        check(common.runtime_workspace(user, folder) == prefix.parent / folder, f"工作区错误：{folder}")
    check(not webui_credits.credits(user, "webui")["missing"], "已安装工作区未能读取 WebUI 许可")
    check(mcp_builtin.data_root(user) == prefix.parent, "MCP 数据目录错误")
    if common.DEB_WITHOUT_MCP:
        check(not webui_mcp.enabled_mcp_servers(), "不含 MCP 的包仍自动启用了服务")
        check(not mcp_builtin.form_defaults()["http_command"], "不含 MCP 的包不应提示运行内置 JAR")
    else:
        jar = mcp_builtin.expand_runtime(mcp_builtin.RUNTIME + "/dlqq_mcp_server.jar", user)
        check(Path(jar) == app / ".runtime/linux/dlqq_mcp_server.jar", "MCP JAR 应位于安装目录")
        with ZipFile(jar) as archive:
            if "py/linux_tray.py" in archive.namelist():
                # 只验证项目 Python 能加载依赖并编译 JAR 内的托盘模块，不执行模块或连接会话总线。
                from dbus_fast.aio import MessageBus
                from dbus_fast.service import ServiceInterface
                check(zipimporter(jar + "/py").get_code("linux_tray") is not None,
                      "无法从内置 MCP JAR 加载 Linux 托盘模块")
    check(not webui_credits.credits(user, "mcp")["missing"], "内置服务许可不完整")
    runpy.run_path("code/webui.py", run_name="deb_import_check")
    from web import webui_state
    check(Path(webui_state.WEB_DIR).samefile(app / "web"), "未定位到安装包的前端资源")
    check(Path(webui_state.LOGO_PNG_PATH).samefile(app / ".runtime/linux/logo.png"), "站点图标错误")
    print("[验包] 用户工程、环境安装路径、工作区、许可和 WebUI 离线导入通过")


if __name__ == "__main__":
    kind, path = sys.argv[1:]
    root = Path(path).resolve()
    if kind == "payload":
        sys.path[:0] = [str(HERE), str(BUILD)]
        import audit_notices
        import linux_python
        runtime = root / ".runtime/linux"
        with_mcp = not (runtime / "without-mcp").exists()
        linux_python.audit(runtime, with_mcp, release=True)
        audit_notices.audit(root, True, with_mcp=with_mcp)
    elif kind == "user":
        verify_user(root)
    else:
        raise SystemExit("未知检查模式")
