"""随包的 dlqq-mcp-server。只管理本 WebUI 启动的 JVM，不接管已有 HTTP 服务。"""
import os
from pathlib import Path
import re
import secrets
import subprocess
import threading


# 已保存的会话用此 ID 关联服务器和工具勾选。切换传输时保持该键稳定。
SERVER_ID = "dlqq-mcp-stdio"
SERVER_NAME = "dlqq-mcp"
SERVER_INFO_NAME = "dlqq-mcp-server"
RUNTIME = Path(__file__).resolve().parents[2] / ".runtime"
HTTP_ARGS = ("--transport", "http", "-json")
_EXPORT = "jdk.httpserver/sun.net.httpserver=ALL-UNNAMED"
_PROVIDER = "DlqqLoopbackProvider"
_MAIN = "com.donglouqiaoque.dlqqmcpserver.mcp.MCPServerMain"
_COMPILE_LOCK = threading.Lock()
_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def config(root, name=SERVER_NAME):
    runtime = Path(root) / ".runtime"
    return {
        "id": SERVER_ID, "name": name, "transport": "http", "managed": True,
        "command": str(runtime / "java/bin/java.exe"),
        "args": " ".join(HTTP_ARGS),
        "stdio_args": f'-Dfile.encoding=UTF-8 -jar "{runtime / "dlqq_mcp_server.jar"}" -json',
        "cwd": str(runtime / "default_workspace"),
    }


def old_default(item):
    """仅升级旧版自动生成、未编辑的 STDIO 配置，包括迁移来的工程路径。"""
    if (item.get("id") != SERVER_ID or item.get("name") != SERVER_NAME or
            item.get("transport") != "stdio" or "managed" in item):
        return False
    command = str(item.get("command") or "").replace("\\", "/")
    suffix = "/.runtime/java/bin/java.exe"
    if not command.endswith(suffix):
        return False
    runtime = command[:-len(suffix)] + "/.runtime"
    jar = runtime + "/dlqq_mcp_server.jar"
    return (str(item.get("cwd") or "").replace("\\", "/") == runtime + "/default_workspace"
            and str(item.get("args") or "").replace("\\", "/") in
            (f"-Dfile.encoding=UTF-8 -jar {jar}", f'-Dfile.encoding=UTF-8 -jar "{jar}"'))


def _classes():
    # 源码环境使用随包 JDK。发行包由 make_release 预编译，精简 JRE 无需 javac。
    classes = RUNTIME / "mcp-http"
    target = classes / (_PROVIDER + ".class")
    source = Path(__file__).with_name(_PROVIDER + ".java")
    compiler = RUNTIME / "java/bin/javac.exe"
    with _COMPILE_LOCK:
        if target.is_file() and (not compiler.is_file() or target.stat().st_mtime_ns >= source.stat().st_mtime_ns):
            return classes
        if not compiler.is_file():
            raise OSError("缺少内置 MCP 的本机 HTTP 监听组件，请检查发行包")
        result = subprocess.run(
            [str(compiler), "--add-exports", _EXPORT, "-encoding", "UTF-8", "-proc:none",
             "-d", str(classes), str(source)], capture_output=True, timeout=30, creationflags=_FLAGS)
        if result.returncode or not target.is_file():
            raise OSError("编译 MCP 本机监听组件失败：" + result.stderr.decode("utf-8", "replace")[-500:])
    return classes


def terminate(proc):
    if proc and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=3)


def start(timeout, process_hook):
    """只信任本次子进程报告的端口与随机路径，绝不探测或复用其他实例。"""
    path = "/mcp/" + secrets.token_urlsafe(24)
    cp = os.pathsep.join([str(RUNTIME / "dlqq_mcp_server.jar"), str(_classes())])
    command = [str(RUNTIME / "java/bin/java.exe"), "-Dfile.encoding=UTF-8",
               "--add-exports", _EXPORT, "-Dcom.sun.net.httpserver.HttpServerProvider=" + _PROVIDER,
               "-cp", cp, _MAIN, *HTTP_ARGS, "--path", path]
    cwd = RUNTIME / "default_workspace"
    cwd.mkdir(exist_ok=True)
    proc = subprocess.Popen(
        command, cwd=str(cwd), stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
        errors="replace", creationflags=_FLAGS)
    ready = threading.Event()
    endpoint = []
    pattern = re.compile(r"\[HTTP\] MCP server is running: http://localhost:(\d{1,5})" + re.escape(path))

    def drain():
        try:
            with proc.stdout as stream:
                for line in stream:
                    if not endpoint and (match := pattern.fullmatch(line.strip())):
                        port = int(match[1])
                        if 0 < port <= 65535:
                            endpoint.append(f"http://127.0.0.1:{port}{path}")
                            ready.set()
        finally:
            ready.set()

    try:
        if process_hook:
            process_hook(proc)
        threading.Thread(target=drain, daemon=True, name="mcp-http-output").start()
        if not ready.wait(timeout):
            raise OSError("内置 MCP HTTP 启动超时，请检查随包 Java 和服务器日志")
        if not endpoint or proc.poll() is not None:
            raise OSError(f"内置 MCP HTTP 启动失败（退出码 {proc.poll()}），请检查服务器日志")
        return proc, endpoint[0]
    except BaseException:
        terminate(proc)
        raise
