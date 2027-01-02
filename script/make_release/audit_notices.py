"""Read-only checks for the input tree and final WebUI distribution."""
from __future__ import annotations

import argparse
from compression import zstd
import decimal
from hashlib import sha256
import json
from pathlib import Path
import pyexpat
import re
import sqlite3
import ssl
import sys
import unicodedata
from zipfile import ZipFile
import zlib

ASSETS = {
    "dompurify/purify.min.js": "8053ee2a6a09f9d50f7fcd6fb7f07072f52c7f3fa9aa12147cab4feaf65ee970",
    "katex/katex.min.css": "00e0b094171b07f58422075f469b4feac2b2f7bce1aeec943c08da4d697f4dcf",
    "katex/katex.min.js": "fa140498b8cfc8302cbe5e7cb1bdbc1f952bc38b3fa258ede09e73edbf9a74bc",
    "marked/marked.umd.js": "bb95d4c15f1289f78486eaacebf3bb18688475ed58a040ef762ed49337090542",
    "xterm/xterm.css": "832f3f2c603b43ad4351ff04970150cc7a873014276db126a6065c6dd81e4872",
    "xterm/xterm.js": "f0aea0f75f48559013ae6643c2479dd737d26da42d5524e6d2b70915ae6523c7",
}


def check(condition, message):
    if not condition:
        raise ValueError(message)


def read(path, *expected):
    text = path.read_text(encoding="utf-8-sig")
    check(text.strip(), f"Empty notice: {path}")
    for token in expected:
        check(token in text, f"{path} missing {token!r}")
    return text


def java(runtime, release):
    jre = runtime / "java"
    info = dict(re.findall(r'^(\w+)="([^"]*)"', read(jre / "release"), re.M))
    if release:
        check((jre / "LICENSE").read_bytes() == (jre / "legal/java.base/LICENSE").read_bytes(),
              "The JRE license must match the original java.base license")
    modules = set(info["MODULES"].split())
    check("java.base" in modules, "Missing java.base")
    check("jdk.httpserver" in modules, "Missing HTTP server module")
    for module in modules:
        for filename in ("LICENSE", "ADDITIONAL_LICENSE_INFO", "ASSEMBLY_EXCEPTION"):
            read(jre / "legal" / module / filename)
    read(jre / "legal/java.base/ADDITIONAL_LICENSE_INFO", "Classpath Exception")
    read(jre / "legal/java.base/LICENSE", "Version 2, June 1991")
    from web.webui_credits import jar_manifest
    jar = runtime / "dlqq_mcp_server.jar"
    manifest = jar_manifest(jar)
    check(manifest["Implementation-Title"] == "dlqq-mcp-server", "Unexpected MCP server jar")
    with ZipFile(jar) as archive:
        check(archive.testzip() is None, "MCP server jar failed its integrity check")
        for cls in ("protocol/JsonToolOutput", "transport/HttpTransport"):
            check(f"com/donglouqiaoque/dlqqmcpserver/mcp/{cls}.class" in archive.namelist(),
                  f"Missing {cls} in MCP jar")
        policy = next(n for n in archive.namelist() if n.endswith("tool_policy.txt"))
        check(b"dlqq_workspace_permission_get" in archive.read(policy), "Missing workspace permission query")
    expected = set(manifest["Class-Path"].split())
    actual = {p.relative_to(runtime).as_posix() for p in (runtime / "libs").rglob("*.jar")}
    check(expected == actual, f"MCP class path differs from bundled jars: {sorted(expected ^ actual)}")
    print(f"Checked {len(modules)} Java modules, MCP {manifest['Implementation-Version']} and {len(actual)} jars.")


def mcp_files(runtime):
    """The server owns the inventory. Only check presence and byte-for-byte packaging."""
    directory = runtime / "licenses"
    check(directory.is_dir() and directory.resolve() == directory, f"Missing MCP licenses: {directory}")
    files = [p for p in directory.rglob("*") if p.is_file()]
    check(files, f"Empty MCP license directory: {directory}")
    files.extend((runtime / "LICENSE", runtime / "THIRD-PARTY-NOTICES.txt"))
    for path in files:
        check(path.resolve() == path and path.stat().st_size, f"Missing or linked MCP notice: {path}")
    return {path.relative_to(runtime): sha256(path.read_bytes()).digest() for path in files}


def python(runtime, licenses, notices, credits):
    py = runtime / "python"
    check(Path(sys.prefix).samefile(py), "Use the target Python interpreter for this audit")
    version = sys.version.split()[0]
    check(version in notices and version in credits, f"Review CPython {version}")
    if sys.platform.startswith("linux"):
        stdlib = py / "lib" / f"python{sys.version_info.major}.{sys.version_info.minor}"
        read(stdlib / "LICENSE.txt", "PYTHON SOFTWARE FOUNDATION LICENSE VERSION 2")
        read(py / "licenses/THIRD-PARTY-NOTICES.txt", "websockets", "langgraph")
        license_path = (stdlib / "LICENSE.txt").relative_to(py.parents[2]).as_posix()
        check(license_path in credits and license_path in notices, "Review Linux CPython license path")
    else:
        stdlib = py / "Lib"
        read(py / "LICENSE.txt", "PYTHON SOFTWARE FOUNDATION LICENSE VERSION 2",
             "Microsoft Distributable Code", "libffi", "bzip2", "Zstandard")
        read(licenses / "PYTHON-BUNDLED-LIBS.txt", version, ssl.OPENSSL_VERSION.split()[1],
             sqlite3.sqlite_version, zlib.ZLIB_RUNTIME_VERSION, pyexpat.EXPAT_VERSION.split("_")[1],
             decimal.__libmpdec_version__, unicodedata.unidata_version, ".".join(map(str, zstd.zstd_version_info)))
    packages = json.loads(read(py / "licenses/packages.json"))
    versions = {item["name"].lower(): item["version"] for item in packages}
    wheels = list((stdlib / "ensurepip/_bundled").glob("*.whl"))
    check([item.name for item in wheels] == [f"pip-{versions['pip']}-py3-none-any.whl"], "Review ensurepip")
    for name in ("langchain", "langchain-core", "langgraph", "langsmith", "pillow", "pydantic",
                 "tenacity", "pip", "setuptools", "packaging", "websockets", "certifi", "meteorjson"):
        check(f"{name} {versions[name]}" in notices.lower(), f"Review notice for {name}")
    mpl = py / "licenses/meteorjson/LICENSE-MPL-2.0"
    if sys.platform.startswith("linux"):
        site = stdlib / "site-packages"
        mpl = site / f"meteorjson-{versions['meteorjson']}.dist-info/licenses/LICENSE-MPL-2.0"
        cert = site / f"certifi-{versions['certifi']}.dist-info/licenses/LICENSE"
        read(cert, "Mozilla Public License")
        read(licenses / "SOURCE-AVAILABILITY.txt", mpl.relative_to(site).as_posix(), cert.relative_to(site).as_posix())
    read(mpl, "Mozilla Public License")
    print(f"Checked CPython {version}, native components, ensurepip and Python attributions.")


def web(root, notices, credits):
    libs = root / "web/libs"
    expected = set(ASSETS)
    for name, version in (("dompurify", "3.4.18"), ("katex", "0.19.1"), ("marked", "18.2.1"), ("xterm", "5.3.0")):
        check(version in credits and version in notices, f"Review front-end version {name}")
        expected.add(name + "/LICENSE")
        read(libs / name / "LICENSE", "Apache License" if name == "dompurify" else "Copyright")
    for name, digest in ASSETS.items():
        data = (libs / name).read_bytes().replace(b"\r\n", b"\n")
        check(sha256(data).hexdigest() == digest, f"Review bundled asset {name}")
    fonts = libs / "katex/fonts"
    read(fonts / "OFL.txt", "SIL OPEN FONT LICENSE")
    expected.add("katex/fonts/OFL.txt")
    digest = sha256()
    for font in sorted(fonts.iterdir(), key=lambda path: path.name):
        if font.name != "OFL.txt":
            expected.add(font.relative_to(libs).as_posix())
            digest.update(font.name.encode() + b"\0" + font.read_bytes())
    check(digest.hexdigest() == "ff0928f43fa78242dde9589352fef9444be11705407f3f4cb5a7e5d75b67452c",
          "Review KaTeX font attribution")
    actual = {p.relative_to(libs).as_posix() for p in libs.rglob("*") if p.is_file()}
    check(actual == expected, f"Review web assets: {sorted(actual ^ expected)}")
    print("Checked front-end libraries, font set and license files.")


def audit(root, release, *, with_mcp=True):
    sys.path.insert(0, str(root / "code"))
    from core import common
    from web.webui_credits import WEBUI_LICENSE_FILES, credits
    runtime = common.runtime_dir(root)
    required = {f"{file}.txt" for file in WEBUI_LICENSE_FILES}
    actual = {p.name for p in (root / "licenses").iterdir()}
    check(actual == required, f"Unexpected WebUI license inventory: {sorted(actual ^ required)}")
    read(root / "LICENSE", "MIT License", "Copyright (c) 2026 鸫楼桥鹊", "Permission is hereby granted")
    for file in required:
        read(root / "licenses" / file)
    read(root / "licenses/SOURCE-AVAILABILITY.txt", "certifi", "meteorjson")
    if with_mcp:
        originals = mcp_files(runtime)
        if release:
            check(originals == mcp_files(common.runtime_dir(Path(__file__).resolve().parents[2])),
                  "Release MCP notices differ from the original files beside the jar")
        print(f"Checked {len(originals)} original MCP notice files.")
        java(runtime, release)
    else:
        check(sys.platform.startswith("linux"), "Only Linux supports a WebUI-only package")
        if release:
            check(common.DEB_WITHOUT_MCP and not any((runtime / name).exists() for name in
                  ("java", "libs", "dlqq_mcp_server.jar", "LICENSE", "THIRD-PARTY-NOTICES.txt", "licenses")),
                  "Unexpected MCP payload or missing WebUI-only marker")
    notices = read(root / "THIRD-PARTY-NOTICES.txt", "dlqq-llm-webui", "SOURCE-AVAILABILITY.txt",
                   "单独管理", "https://github.com/donglouqiaoque/dlqq-mcp-server-java-server",
                   ".runtime/win/LICENSE", ".runtime/win/THIRD-PARTY-NOTICES.txt", ".runtime/win/licenses/",
                   ".runtime/linux/LICENSE", ".runtime/linux/THIRD-PARTY-NOTICES.txt", ".runtime/linux/licenses/")
    html = read(root / "web/index.html", 'data-credit="webui"', 'data-credit="mcp"', '/assert/js/system/credits.js')
    ui_html, mcp_html = html.split('id="creditWebui"', 1)[1].split('id="creditMcp"', 1)
    mcp_html = mcp_html.split("</section>", 1)[0]
    check("credit-docs" in mcp_html and "credit-python" not in mcp_html, "MCP must display server notices")
    check("credit-docs" in ui_html and "credit-python" in ui_html, "Missing WebUI credits panel")
    data = credits(root, "webui")
    check(not data["missing"] and data["packages"], f"Incomplete WebUI credits: {data['missing']}")
    check(not any(row["name"].lower().startswith(("bleak", "dbus-fast", "winrt-")) for row in data["packages"]),
          "MCP-only Python packages in WebUI credits")
    check(all(not f["path"].startswith(".runtime/") for f in data["files"]), "MCP documents in WebUI")
    python(runtime, root / "licenses", notices, ui_html)
    web(root, notices, ui_html)
    print("Notice checks passed. Confirm corresponding sources before publishing.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("--release", action="store_true")
    args = parser.parse_args()
    audit(args.root.resolve(), args.release)
