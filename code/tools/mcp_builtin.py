"""dlqq-mcp 的两套连接预设。只有 STDIO 由 WebUI 启动。"""
from pathlib import Path
import shlex

from core import common


# 旧会话和工具快照继续使用原有的 STDIO ID 和公共工具名前缀。
SERVER_ID = "dlqq-mcp-stdio"
SERVER_NAME = "dlqq-mcp"
HTTP_ID = "dlqq-mcp-http"
SERVER_INFO_NAME = "dlqq-mcp-server"
DEFAULT_URL = "http://127.0.0.1:49129/mcp"
RUNTIME = "${runtime}"
JAR = RUNTIME + "/dlqq_mcp_server.jar"


def java_command():
    return RUNTIME + ("/java/bin/java.exe" if common.runtime_platform() == "win" else "/java/bin/java")


def stdio_config():
    return {
        "id": SERVER_ID, "name": SERVER_NAME, "transport": "stdio", "enabled": not common.DEB_WITHOUT_MCP,
        "command": java_command(),
        "args": f'-Dfile.encoding=UTF-8 -jar "{JAR}" -json',
        "cwd": RUNTIME + "/default_workspace",
    }


def unavailable(server):
    """无内置服务的 Debian 包仍允许用户自定义命令或连接外部服务。"""
    if not common.DEB_WITHOUT_MCP or server.get("id") != SERVER_ID:
        return False
    preset = stdio_config()
    return all(server.get(key) == preset[key] for key in ("transport", "command", "args"))


def data_root(root):
    """安装版的服务端程序留在安装目录，只有数据和工作区使用个人目录。"""
    return common.runtime_dir(root) if common.resource_root(root) != Path(root) else None


def http_config():
    return {"id": HTTP_ID, "name": HTTP_ID, "transport": "http", "enabled": False,
            "url": DEFAULT_URL, "result_format": "json"}


def form_defaults():
    """HTTP 输出格式只能由独立服务的启动参数控制，命令仅供用户复制。"""
    stdio = stdio_config()
    runtime = "./" + common.runtime_dir(".").as_posix()
    java = stdio["command"].replace(RUNTIME, runtime)
    jar = runtime + "/dlqq_mcp_server.jar"
    root = common.find_root()
    data = data_root(root)
    if data is not None:
        app = common.runtime_dir(common.resource_root(root))
        java = f"DLQQ_MCP_DATA_ROOT={shlex.quote(str(data))} {shlex.quote(str(app / 'java/bin/java'))}"
        jar = shlex.quote(str(app / "dlqq_mcp_server.jar"))
    if common.runtime_platform() == "win":
        java, jar = java.replace("/", "\\"), jar.replace("/", "\\")
    command = (f'{java} "-Dfile.encoding=UTF-8" -jar {jar} '
               "--transport http --host 127.0.0.1 --port 49129 --path /mcp -json")
    return {**stdio, "http_id": HTTP_ID, "url": DEFAULT_URL,
            "http_command": "" if common.DEB_WITHOUT_MCP else command}


def expand_runtime(value, root):
    """拆分参数后再展开，避免含空格的安装路径被拆成多个参数。"""
    if value in (java_command(), JAR):
        return str(common.runtime_dir(common.resource_root(root)) / value[len(RUNTIME) + 1:])
    if value == RUNTIME:
        return str(common.runtime_dir(root))
    if value == RUNTIME + "/default_workspace":
        return str(common.runtime_workspace(root, "default_workspace"))
    if value.startswith(RUNTIME + "/"):
        return str(common.runtime_dir(root) / value[len(RUNTIME) + 1:])
    return value


def old_default(item):
    """仅升级旧版自动生成、未编辑的 STDIO 配置，包括迁移来的工程路径。"""
    if (item.get("id") != SERVER_ID or item.get("name") != SERVER_NAME or
            item.get("transport") != "stdio" or "managed" in item or "enabled" in item):
        return False
    command = str(item.get("command") or "").replace("\\", "/")
    suffix = "/.runtime/java/bin/java.exe"
    if not command.endswith(suffix):
        return False
    runtime = command[:-len(suffix)] + "/.runtime"
    jar = runtime + "/dlqq_mcp_server.jar"
    return (str(item.get("cwd") or "").replace("\\", "/") == runtime + "/default_workspace"
            and str(item.get("args") or "").replace("\\", "/") in
            (f"-Dfile.encoding=UTF-8 -jar {jar}", f'-Dfile.encoding=UTF-8 -jar "{jar}"',
             f"-Dfile.encoding=UTF-8 -jar {jar} -json", f'-Dfile.encoding=UTF-8 -jar "{jar}" -json'))
