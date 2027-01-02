"""从当前 Linux 工程生成可独立安装的 Debian 包，验证成功后才替换同版本产物。"""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from zipfile import BadZipFile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RUNTIME = ROOT / ".runtime/linux"
BUILD = ROOT / "script/make_runtime"
sys.path[:0] = [str(HERE), str(BUILD)]
import audit_notices
import linux_python
from check_deb import verify_package


JRE_MODULES = (
    "java.base,java.desktop,java.instrument,java.logging,java.management,java.naming,"
    "java.net.http,java.prefs,java.scripting,java.security.jgss,java.security.sasl,java.sql,"
    "java.sql.rowset,java.transaction.xa,java.xml,java.xml.crypto,jdk.charsets,jdk.crypto.cryptoki,"
    "jdk.crypto.ec,jdk.localedata,jdk.management,jdk.naming.dns,jdk.httpserver,jdk.net,"
    "jdk.nio.mapmode,jdk.security.auth,jdk.security.jgss,jdk.unsupported,jdk.unsupported.desktop,"
    "jdk.xml.dom,jdk.zipfs"
)
MCP_FILES = ("dlqq_mcp_server.jar", "LICENSE", "THIRD-PARTY-NOTICES.txt")
DEMO = ("chars.json", "config.json", "generation_config.json", "meta.json",
        "model.safetensors", "model.safetensors.sha256")
CONFIGS = ("train/chat_demo", "train/dlqq_exam", "train/dlqq_llm", "train/dlqq_poem", "finetune/local_lora")


def run(*args, cwd=ROOT, capture=False):
    return subprocess.run(args, cwd=cwd, check=True, text=True,
                          stdout=subprocess.PIPE if capture else None).stdout


def identity(with_mcp):
    meta = json.loads((ROOT / "code/config/version.json").read_text(encoding="utf-8"))
    name, tag = meta["project_name"].strip(), meta["version"].strip()
    if not re.fullmatch(r"[a-z0-9][a-z0-9.+-]+", name):
        raise ValueError(f"Debian 包名不合法：{name!r}")
    match = re.fullmatch(r"[vV]?(\d+(?:\.\d+)*)(?:-([a-zA-Z0-9.]+))?(\+[a-zA-Z0-9.]+)?", tag)
    if not match:
        raise ValueError(f"不支持的版本号：{tag!r}")
    number, pre, suffix = match.groups()
    version = number + ("~" + pre if pre else "") + (suffix or "") + "-3"
    # 同一软件使用同一包名和数据目录，完整包可直接升级无内置 MCP 版本。
    if not with_mcp:
        version += "~nomcp1"
    arch = run("dpkg", "--print-architecture", capture=True).strip()
    expected = {"x86_64": "amd64", "aarch64": "arm64"}.get(platform.machine())
    if arch != expected or not sys.platform.startswith("linux"):
        raise ValueError(f"只支持在对应的 amd64 或 arm64 Linux 本机打包，当前为 {arch}")
    return name, tag, version, arch


def copy(source, dest, *, executable=False):
    linux_python.regular(source)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, dest)
    dest.chmod(0o755 if executable else 0o644)


def selected(directory, suffixes=()):
    if directory.resolve() != directory or not directory.is_dir():
        raise ValueError(f"缺少目录或目录含链接：{directory}")
    for folder, dirs, names in directory.walk():
        dirs[:] = [d for d in dirs if not d.startswith(".") and d != "__pycache__"]
        for name in names:
            path = folder / name
            if name.startswith(".") or name.endswith((".pyc", ".pyo")):
                continue
            if path.is_symlink() or not path.is_file():
                raise ValueError(f"拒绝打包链接或特殊文件：{path}")
            if not suffixes or name.endswith(suffixes):
                yield path


def application_files():
    yield from selected(ROOT / "code", (".py",))
    yield ROOT / "code/config/version.json"
    yield ROOT / "web/index.html"
    yield from selected(ROOT / "web/assert", (".js", ".css"))
    yield from selected(ROOT / "web/libs")
    yield from selected(ROOT / "licenses")
    yield ROOT / "LICENSE"
    yield ROOT / "THIRD-PARTY-NOTICES.txt"
    for name in CONFIGS:
        yield ROOT / "properties" / (name + ".properties")
    for name in DEMO:
        yield ROOT / "model/chat_demo" / name
    yield ROOT / "res/chat_demo/chat_demo.jsonl"


def preflight(args):
    for path in (ROOT / ".runtime", RUNTIME, RUNTIME / "python"):
        if path.is_symlink():
            raise ValueError(f"运行时目录指向其他位置：{path}")
    if args.with_mcp:
        needed = [*MCP_FILES, "libs", "licenses", "java/bin/jlink", "java/jmods", "java/legal", "java/release"]
        missing = [str(RUNTIME / name) for name in needed if not (RUNTIME / name).exists()]
        if missing:
            raise ValueError("完整包缺少以下 MCP 或 JDK 文件：\n  " + "\n  ".join(missing)
                             + "\n如需明确构建不含内置 MCP 的包，请加 --without-mcp。")
        for name in (*MCP_FILES, "java/release", "java/bin/jlink"):
            linux_python.regular(RUNTIME / name)
        if not os.access(RUNTIME / "java/bin/jlink", os.X_OK):
            raise ValueError("项目 JDK 的 jlink 不可执行")
        for module in JRE_MODULES.split(","):
            linux_python.regular(RUNTIME / "java/jmods" / (module + ".jmod"))
        if not list(selected(RUNTIME / "libs", (".jar",))):
            raise ValueError("MCP libs 目录中没有依赖 JAR")
    for source in application_files():
        if source.resolve() != source or not source.is_file():
            raise ValueError(f"缺少发行文件或文件指向其他位置：{source}")
    for tool in ("dpkg-deb", "dpkg-shlibdeps", "objdump", "desktop-file-validate"):
        if not shutil.which(tool):
            raise ValueError(f"找不到构建工具 {tool}，请检查 dpkg、dpkg-dev、binutils 和 desktop-file-utils")
    if args.audit_only or args.skip_build:
        run("bash", HERE.parent / "compile_start/compile_start.sh", "--check")
    run(sys.executable, "-I", "-B", ROOT / "code/local_model/model_signature.py",
        "--mode", "verify", "--file", "model/chat_demo/model.safetensors", "--quiet")
    linux_python.audit(RUNTIME, args.with_mcp)
    audit_notices.audit(ROOT, False, with_mcp=args.with_mcp)
    run(sys.executable, "-I", "-B", BUILD / "check_workflows.py", ROOT)
    if not (args.audit_only or args.skip_build):
        run("bash", HERE.parent / "compile_start/compile_start.sh")


def stage_mcp(runtime):
    java = RUNTIME / "java"
    run(java / "bin/jlink", "--module-path", java / "jmods", "--add-modules", JRE_MODULES,
        "--output", runtime / "java", "--strip-debug", "--no-man-pages", "--no-header-files",
        "--compress=zip-6")
    copy(java / "legal/java.base/LICENSE", runtime / "java/LICENSE")
    for name in MCP_FILES:
        copy(RUNTIME / name, runtime / name)
    for folder, extensions in (("libs", (".jar",)), ("licenses", ())):
        for path in selected(RUNTIME / folder, extensions):
            copy(path, runtime / path.relative_to(RUNTIME))


def write(path, body, *, executable=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    path.chmod(0o755 if executable else 0o644)


def stage(tree, name, with_mcp):
    app = tree / "opt" / name
    runtime = app / ".runtime/linux"
    for path in application_files():
        dest = app / path.relative_to(ROOT)
        if path.stat().st_size or path.suffix != ".py":
            copy(path, dest)
        else:
            write(dest, "")
    for path in ("start.sh", "logo.png", "logo.ico"):
        copy(RUNTIME / path, runtime / path, executable=path == "start.sh")
    copy(HERE / "deb_launch.py", runtime / "deb_launch.py")
    if with_mcp:
        stage_mcp(runtime)
    else:
        write(runtime / "without-mcp", "WebUI only\n")
    linux_python.stage(runtime / "python", Path("/opt") / name / ".runtime/linux/python", with_mcp)
    write(tree / "usr/bin" / name, f'''#!/bin/bash
set -euo pipefail
self=$(realpath -e -- "$0")
runtime=$(realpath -e -- "$(dirname -- "$self")/../../opt/{name}/.runtime/linux")
unset PYTHONHOME PYTHONPATH
exec "$runtime/python/bin/python3" -I -B "$runtime/deb_launch.py" "$@"
''', executable=True)
    desktop = tree / "usr/share/applications" / (name + ".desktop")
    write(desktop, f"""[Desktop Entry]
Type=Application
Name=DLQQ LLM WebUI
Name[zh_CN]=鸫楼桥鹊AI大模型WebUI
Comment=Open the local AI web console
Comment[zh_CN]=打开本地 AI 控制台
Exec={name}
Icon={name}
Terminal=false
Categories=Development;
""")
    run("desktop-file-validate", desktop)
    copy(runtime / "logo.png", tree / "usr/share/icons/hicolor/256x256/apps" / (name + ".png"))
    copyright_text = (app / "LICENSE").read_text(encoding="utf-8")
    copyright_text += (f"\nComponent notices: /opt/{name}/THIRD-PARTY-NOTICES.txt\n"
                       f"Python packages: /opt/{name}/.runtime/linux/python/licenses/THIRD-PARTY-NOTICES.txt\n")
    write(tree / "usr/share/doc" / name / "copyright", copyright_text)
    for path in tree.rglob("*"):
        if not path.is_symlink():
            path.chmod(0o755 if path.is_dir() or path.stat().st_mode & 0o111 else 0o644)


def dependencies(work, tree):
    # 同时检查解释器、扩展模块、wheel 私有动态库和精简 JRE，按构建系统的 symbols 表推导最低版本。
    binaries = []
    private = set()
    for path in tree.rglob("*"):
        if path.is_file() and not path.is_symlink():
            with path.open("rb") as f:
                if f.read(4) != b"\x7fELF":
                    continue
            binaries.append(str(path.relative_to(work)))
            if ".so" in path.name:
                private.add(str(path.parent.relative_to(work)))
    result = run("dpkg-shlibdeps", "-O", "--warnings=0", "-S" + str(tree.relative_to(work)),
                 *("-l" + d for d in sorted(private)), *sorted(binaries), cwd=work, capture=True)
    found = next((s.split("=", 1)[1] for s in result.splitlines() if s.startswith("shlibs:Depends=")), "")
    if "libc6" not in found:
        raise ValueError(f"无法识别运行库依赖：{result}")
    # Ayatana 由主机提供 GTK 3、GIO 和 D-Bus 菜单，两个包型共用同一托盘。
    return "bash, coreutils, ca-certificates, libayatana-appindicator3-1, " + found


def control(work, tree, name, version, arch, with_mcp):
    maintainer = os.environ.get("DEB_MAINTAINER", "鸫楼桥鹊 <noreply@localhost>")
    if not re.fullmatch(r"[^<>\r\n]+ <[^<>\s]+@[^<>\s]+>", maintainer):
        raise ValueError("DEB_MAINTAINER 格式应为 姓名 <邮箱>")
    write(work / "debian/control", f"Source: {name}\nMaintainer: {maintainer}\nSection: utils\nPriority: optional\n"
          f"\nPackage: {name}\nArchitecture: any\nDescription: DLQQ LLM WebUI\n")
    (tree / "DEBIAN").mkdir()
    depends = dependencies(work, tree)
    size = sum(max(1, (p.lstat().st_size + 1023) // 1024) if p.is_file() else 1 for p in tree.rglob("*"))
    variant = "with the built-in MCP server" if with_mcp else "without the built-in MCP server"
    write(tree / "DEBIAN/control", f"""Package: {name}
Version: {version}
Section: utils
Priority: optional
Architecture: {arch}
Maintainer: {maintainer}
Installed-Size: {size}
Depends: {depends}
Recommends: xdg-utils
Homepage: https://www.donglouqiaoque.com
Description: Local AI web console {variant}
 DLQQ LLM WebUI includes a private CPython runtime, chat and agent tools.
 Model training libraries can be installed separately from the console.
""")


def build(name, tag, version, arch, with_mcp):
    output = ROOT
    for part in (".release", f"{name}-{tag}", "deb"):
        output = output / part
        if output.is_symlink():
            raise ValueError(f"拒绝通过目录链接写入发行包：{output}")
        output.mkdir(exist_ok=True)
    dest = output / f"{name}_{version}_{arch}.deb"
    if dest.is_symlink() or (dest.exists() and not dest.is_file()):
        raise ValueError(f"输出位置不是普通文件：{dest}")
    with tempfile.TemporaryDirectory(prefix=".build-", dir=output) as temp:
        work = Path(temp)
        tree = work / "debian" / name
        print("[构建] 准备独立发行目录和 Debian 元数据", flush=True)
        stage(tree, name, with_mcp)
        control(work, tree, name, version, arch, with_mcp)
        package = work / dest.name
        run("dpkg-deb", "--root-owner-group", "-Zxz", "-z5", "--build", tree, package)
        verify_package(package, work, name, version, arch, with_mcp)
        digest = sha256(package.read_bytes()).hexdigest()
        package.replace(dest)
    print(f"[完成] {dest}\nSHA-256  {digest}")


def main():
    parser = argparse.ArgumentParser(prog="make_release_env.sh", description="构建 Linux Debian 发行包（默认包含内置 MCP）")
    parser.add_argument("--audit-only", action="store_true", help="只读核对输入、许可、依赖和离线工作流")
    parser.add_argument("--skip-build", action="store_true", help="只核对并沿用已生成的 Linux 启动入口")
    parser.add_argument("--without-mcp", dest="with_mcp", action="store_false", help="明确省略内置 MCP、JRE 和蓝牙依赖")
    args = parser.parse_args()
    os.umask(0o022)
    name, tag, version, arch = identity(args.with_mcp)
    print(f"[预检] {name} {version} ({arch})", "完整包" if args.with_mcp else "无内置 MCP", flush=True)
    preflight(args)
    if args.audit_only:
        print("[完成] 只读预检通过，未生成发行文件。")
        return
    build(name, tag, version, arch, args.with_mcp)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, ImportError, RuntimeError, BadZipFile, subprocess.CalledProcessError) as exc:
        sys.exit(f"[错误] {exc}")
