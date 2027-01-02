# -*- coding: utf-8 -*-
"""分别读取 WebUI 和内置 MCP Server 已分发的许可材料。请求只接受组件名。"""
import json
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from core import common

WEBUI_LICENSE_FILES = (
    "README", "SOURCE-AVAILABILITY", "APACHE-2.0", "BSD-2-CLAUSE",
    "BSD-3-CLAUSE", "PYTHON-BUNDLED-LIBS", "UNICODE-LICENSE", "QQBOT-NODEJS-MIT",
)


def jar_manifest(jar):
    with ZipFile(jar) as archive:
        info = archive.getinfo("META-INF/MANIFEST.MF")
        if info.file_size > 256 * 1024:
            raise ValueError("MCP 清单过大")
        raw = archive.read(info).decode("utf-8").replace("\r\n", "\n").replace("\n ", "")
    return dict(line.split(": ", 1) for line in raw.split("\n\n", 1)[0].splitlines() if ": " in line)


def _read(path):
    if path.resolve() != path or not path.is_file() or path.stat().st_size > 1024 * 1024:
        raise ValueError(path.name)
    return path.read_text(encoding="utf-8-sig")


def _mcp_documents(directory):
    # 服务端维护清单。只从随包目录读取文本，不接受来自浏览器的路径。
    if directory.resolve() != directory or not directory.is_dir():
        return []
    return sorted(path for path in directory.rglob("*")
                  if path.suffix.lower() in ("", ".txt", ".md") and path.is_file()
                  and not path.name.startswith(".") and path.resolve() == path)


def credits(root, component):
    if component not in ("webui", "mcp"):
        raise ValueError("请选择 WebUI 或 MCP")
    root = common.resource_root(Path(root).resolve())
    runtime = common.runtime_dir(root)
    base = runtime if component == "mcp" else root
    missing, files, packages = [], [], []
    version = ""
    if component == "mcp":
        if common.DEB_WITHOUT_MCP:
            return dict(component=component, version="", bundled=False,
                        runtime=runtime.relative_to(root).as_posix(), files=[], packages=[], missing=[])
        jar = runtime / "dlqq_mcp_server.jar"
        try:
            if jar.resolve() != jar:
                raise ValueError(jar.name)
            version = jar_manifest(jar).get("Implementation-Version", "")
        except (BadZipFile, KeyError, OSError, ValueError):
            missing.append(jar.relative_to(root).as_posix())
        documents = _mcp_documents(runtime / "licenses")
        if not documents:
            missing.append((runtime / "licenses").relative_to(root).as_posix() + "/")
    else:
        documents = [root / "licenses" / (name + ".txt") for name in WEBUI_LICENSE_FILES]
        manifest = runtime / "python/licenses/packages.json"
        try:
            packages = json.loads(_read(manifest))
            if not isinstance(packages, list) or not packages:
                raise ValueError("缺少 Python 许可清单")
        except (OSError, ValueError):
            packages = []
            missing.append(manifest.relative_to(root).as_posix())
    for path in (base / "LICENSE", base / "THIRD-PARTY-NOTICES.txt", *documents):
        name = path.relative_to(root).as_posix()
        try:
            files.append({"path": name, "text": _read(path)})
        except (OSError, ValueError):
            missing.append(name)
    return dict(component=component, version=version, runtime=runtime.relative_to(root).as_posix(),
                files=files, packages=packages, missing=missing)
