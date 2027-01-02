"""Resolve runtime distributions, audit licenses and copy only owned files."""
from __future__ import annotations

import argparse
from collections import deque
from email.utils import getaddresses
from importlib import metadata
from pathlib import Path
import json
import re
import shutil
import sys

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PYTHON = Path(sys.prefix).resolve()
SITE = PYTHON / "Lib" / "site-packages"
LICENSE_FILE = re.compile(r"^(?:licen[cs]e|copying|notice|copyright|authors|third[-_]party)(?:$|[._-])", re.I)
APPROVED = {
    "MIT", "MIT-CMU", "BSD-2-Clause", "BSD-3-Clause", "Apache-2.0", "PSF-2.0",
    "Apache-2.0 OR BSD-2-Clause", "MIT OR Apache-2.0", "Apache-2.0 OR MIT",
    "MPL-2.0", "MPL-2.0 AND (Apache-2.0 OR MIT)",
}


def read_pins(path):
    pins = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        spec, _, license_id = line.partition("#")
        if not spec.strip():
            continue
        name, version = spec.strip().split("==", 1)
        key = canonicalize_name(name)
        if key in pins or license_id.strip() not in APPROVED:
            raise ValueError(f"Duplicate or unreviewed runtime requirement: {line}")
        pins[key] = version, license_id.strip()
    return pins


def requirements():
    pins = read_pins(HERE / "constraints.txt")
    roots = []
    for line in (HERE / "requirements.txt").read_text(encoding="utf-8").splitlines():
        spec = line.partition("#")[0].strip()
        if spec and not spec.startswith("-c "):
            roots.append(Requirement(spec))
    return pins, roots


def resolve(site, *, strict=False, requirements_data=None):
    """Follow extras and platform markers. A shared namespace is not a distribution."""
    pins, roots = requirements_data if requirements_data is not None else requirements()
    installed = {}
    for dist in metadata.distributions(path=[str(site)]):
        key = canonicalize_name(dist.name)
        if key in installed and key in pins:
            raise ValueError(f"Multiple versions installed: {key}")
        installed[key] = dist

    required, seen = {}, set()
    # Bundle the BLE backend too, but the WebUI inventory follows only its own roots.
    webui = set()
    queue = deque((canonicalize_name(r.name) != "bleak", r) for r in roots)
    while queue:
        owner, req = queue.popleft()
        key = canonicalize_name(req.name)
        if key not in pins:
            raise ValueError(f"Unreviewed dependency {req}. Review constraints and licenses first.")
        dist = installed.get(key)
        version, license_id = pins[key]
        if not dist or dist.version != version or not req.specifier.contains(version, prereleases=True):
            found = dist.version if dist else "missing"
            raise ValueError(f"Expected {key}=={version} for {req}, found {found}. Rebuild the runtime.")
        declared = dist.metadata.get("License-Expression")
        if declared and declared.strip() != license_id:
            raise ValueError(f"License changed for {key}: {declared} vs {license_id}")
        required[key] = dist, license_id
        if owner:
            webui.add(key)
        for extra in {""} | req.extras:
            if (owner, key, extra) in seen:
                continue
            seen.add((owner, key, extra))
            for spec in dist.requires or ():
                dep = Requirement(spec)
                if dep.marker is None or dep.marker.evaluate({"extra": extra}):
                    queue.append((owner, dep))
    if pins.keys() != required.keys():
        raise ValueError(f"Unused pins need review: {sorted(pins.keys() - required.keys())}")
    if strict and installed.keys() != required.keys():
        raise ValueError(f"Unexpected release packages: {sorted(installed.keys() - required.keys())}")
    return required, webui


def copy(source, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, dest)


def owned_files(site, dist):
    files = dist.files
    if not files:
        raise ValueError(f"{dist.name} has no installed file manifest")
    for record in files:
        path = Path(record)
        if path.parts[0] == "..":  # Wheel entry points under Scripts, outside site-packages.
            continue
        if path.anchor or ".." in path.parts:
            raise ValueError(f"Unsafe RECORD path in {dist.name}: {record}")
        if "__pycache__" in path.parts or path.suffix in {".pyc", ".pyo"}:
            continue
        src = site / path
        if not src.is_file() or not src.resolve().is_relative_to(site):
            raise ValueError(f"Missing or external file in {dist.name}: {record}")
        yield path


def legal_files(dist, paths):
    """Preserve nested vendored notices, not only the first LICENSE found."""
    result = {}
    for path in paths:
        parts = path.parts
        if parts[0].endswith(".dist-info") and len(parts) >= 3 and parts[1] == "licenses":
            relative = Path(*parts[2:])
        elif LICENSE_FILE.match(path.name) and path.suffix not in {".py", ".pyi", ".pyd"}:
            relative = Path(path.name) if parts[0].endswith(".dist-info") else Path("vendored") / path
        else:
            continue
        if relative in result and result[relative] != path:
            raise ValueError(f"Ambiguous notice: {dist.name} {relative}")
        result[relative] = path
    if not any(len(p.parts) == 1 and re.match(r"^(?:licen[cs]e|copying)", p.name, re.I) for p in result):
        raise ValueError(f"No license in {dist.name} {dist.version}")
    for name in dist.metadata.get_all("License-File", []):
        if Path(name) not in result:
            raise ValueError(f"Missing declared notice: {dist.name} {name}")
    return result


def attribution(site, dist, paths, credits):
    """Keep file headers for packages with only a generic license in dist-info."""
    if not credits:
        for path in paths:
            if path.suffix not in {".py", ".pyi"} or "_vendor" in path.parts:
                continue
            with (site / path).open("rb") as stream:
                header = stream.read(1500).decode("utf-8", "replace").splitlines()[:20]
            for line in header:
                line = line.lstrip("# ").rstrip()
                if re.match(r"^Copyright (?:\(c\) |© )?(?:\d{4}|.+ \(\d{4})", line, re.I) and line not in credits:
                    credits.append(line)
    if credits:
        return ""
    # Metadata authors are not necessarily copyright holders.
    author = dist.metadata.get("Author")
    if not author:
        author = ", ".join(name for name, _ in getaddresses(dist.metadata.get_all("Author-email", [])) if name)
    if not author:
        raise ValueError(f"Review missing attribution in {dist.name}")
    return author


def prepare_launchers():
    """Regenerate pip console launchers for the final path, while still in staging."""
    import base64
    import csv
    from hashlib import sha256
    from pip._vendor.distlib.scripts import ScriptMaker, enquote_executable

    if PYTHON.parent != ROOT / ".runtime" / "win" or not PYTHON.name.startswith("python.new-"):
        raise ValueError("Launchers may be prepared only in the staging interpreter")
    scripts = PYTHON / "Scripts"
    maker = ScriptMaker(None, str(scripts))
    maker.executable = enquote_executable(str(PYTHON.with_name("python") / "python.exe"))
    maker.clobber = True
    maker.variants = {""}
    shebang = b"#!" + maker.executable.encode("utf-8")
    updated = 0
    for dist in metadata.distributions(path=[str(SITE)]):
        record = next((SITE / f for f in dist.files or () if f.name == "RECORD"
                       and len(f.parts) == 2 and f.parent.name.endswith(".dist-info")), None)
        if not record or record.resolve() != record:
            continue
        with record.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.reader(stream))
        entries = {ep.name: ep.value for ep in dist.entry_points if ep.group == "console_scripts"}
        dirty = False
        for row in rows:
            path = Path(row[0])
            if path.parent != Path("../../Scripts"):
                continue
            target = scripts / path.name
            if target.resolve() != target or not target.is_file():
                continue
            data = target.read_bytes()
            if shebang in data:
                continue
            if path.suffix.lower() == ".exe":
                name = path.stem
                value = entries.get(name)
                if dist.name == "pip" and re.fullmatch(r"pip\d+(\.\d+)?", name):
                    value = entries.get("pip")
                if not value or not re.fullmatch(r"[\w.-]+", name):
                    continue
                maker.make(f"{name} = {value}")
            elif not path.suffix and re.fullmatch(rb'#![^\n]*python\.exe"?\r?', data.partition(b"\n")[0], re.I):
                target.write_bytes(shebang + b"\n" + data.partition(b"\n")[2])
            else:
                continue
            data = target.read_bytes()
            if shebang not in data:
                raise ValueError(f"Failed to relocate {path.name}")
            digest = base64.urlsafe_b64encode(sha256(data).digest()).decode().rstrip("=")
            row[1:] = ["sha256=" + digest, str(len(data))]
            dirty = True
            updated += 1
        if dirty:
            with record.open("w", encoding="utf-8", newline="") as stream:
                csv.writer(stream).writerows(rows)
    print(f"Prepared {updated} Python command launchers for the final interpreter.")



def inventory(target, *, release=False, verify=False):
    target = target.resolve()
    if release and not verify and (target == PYTHON or (target / "Lib/site-packages").exists()):
        raise ValueError("Release must start with a fresh site-packages directory")
    site = target / "Lib/site-packages" if verify else SITE
    packages, webui = resolve(site, strict=release and verify)
    licenses = target / "licenses"
    resources = {
        "PYTHON-LICENSE.txt": target / "LICENSE.txt",
        "PYTHON-BUNDLED-LIBS.txt": ROOT / "licenses/PYTHON-BUNDLED-LIBS.txt",
        "runtime-constraints.txt": HERE / "constraints.txt",
    }
    for filename, src in resources.items():
        dst = licenses / filename
        if not verify:
            copy(src, dst)
        if src.stat().st_size < 100 or src.read_bytes() != dst.read_bytes():
            raise ValueError(f"Missing or incorrect runtime file: {filename}")
    rows, notice_count = [], 0
    for key, (dist, license_id) in sorted(packages.items()):
        paths = list(owned_files(site, dist))
        if release and not verify:
            for path in paths:
                copy(site / path, target / "Lib/site-packages" / path)
        notices = legal_files(dist, paths)
        notice_count += len(notices)
        folder = key.replace("-", "_")
        names, credits = [], []
        for rel, original in sorted(notices.items()):
            src = site / original
            dst = licenses / folder / rel
            if not verify:
                copy(src, dst)
            raw = src.read_bytes()
            if not raw.strip() or raw != dst.read_bytes():
                raise ValueError(f"Missing or corrupt notice: {key}/{rel}")
            names.append(dst.relative_to(target).as_posix())
            if len(rel.parts) == 1:
                lines = raw.decode("utf-8", "replace").splitlines()
                for line in lines:
                    line = line.strip()
                    if re.match(r"^(?:copyright\s+(?:\(c\)|©|\d{4})|©\s*\d{4})", line, re.I):
                        if line not in credits:
                            credits.append(line)
        if key not in webui:
            continue
        author = attribution(site, dist, paths, credits)
        rows.append(dict(name=dist.name, version=dist.version, license=license_id,
                         copyright=credits, author=author, files=names,
                         source=f"https://pypi.org/project/{key}/{dist.version}/#files"))
    write_manifest(licenses, rows, verify)
    if release and not verify:
        versions = ", ".join(f"{dist.name}=={dist.version}" for _, (dist, _) in sorted(packages.items()))
        (target / "VERSION.txt").write_text(
            f"Python {sys.version.split()[0]}\npackages {versions}\n", encoding="utf-8")
    print(f"Verified {len(packages)} runtime packages and {notice_count} notice files. "
          f"WebUI inventory: {len(rows)} packages.")


def write_manifest(licenses, rows, verify, *, platform="win"):
    manifest = licenses / "packages.json"
    text = licenses / "THIRD-PARTY-NOTICES.txt"
    lines = ["WebUI Python packages, including indirect dependencies",
             "Full copyright, license and notice texts are in the indicated files.",
             f"File paths are relative to .runtime/{platform}/python.", ""]
    for row in rows:
        lines += [f"{row['name']} {row['version']}  {row['license']}", *row["copyright"]]
        if row["author"]:
            lines.append(f"Author (package metadata): {row['author']}")
        lines += [row["source"], *row["files"], ""]
    body = "\n".join(lines)
    if verify:
        if json.loads(manifest.read_text(encoding="utf-8")) != rows or text.read_text(encoding="utf-8") != body:
            raise ValueError("Python license inventory out of date")
    else:
        manifest.write_text(json.dumps(rows, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        text.write_text(body, encoding="utf-8")


def smoke_test(*, bluetooth=True):
    if bluetooth:
        import bleak
    import sqlite3
    import ssl
    from PIL import Image, features
    from langchain.messages import HumanMessage
    from langgraph.graph import StateGraph, START, END
    from langsmith import tracing_context
    from pydantic import BaseModel
    from tenacity import Retrying
    from typing import TypedDict
    from websockets.sync.client import connect

    class Probe(TypedDict):
        value: str

    graph = StateGraph(Probe)
    graph.add_node("echo", lambda state: {"value": HumanMessage(content=state["value"]).content})
    graph.add_edge(START, "echo")
    graph.add_edge("echo", END)
    with tracing_context(enabled=False):
        result = graph.compile().invoke({"value": "ready"})
    if result["value"] != "ready" or not all(features.check(f) for f in ("webp", "jpg", "zlib")):
        raise RuntimeError("Graph or image codec check failed")
    print("LangChain, LangGraph, image codecs and WebSockets OK." + (" BLE imports OK." if bluetooth else ""))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--release", type=Path, help="Copy the reviewed dependencies to a release")
    parser.add_argument("--verify", action="store_true", help="Check the active interpreter read-only")
    parser.add_argument("--strict", action="store_true", help="Reject every extra package")
    parser.add_argument("--stage", action="store_true", help="Prepare local commands before activation")
    args = parser.parse_args()
    if args.stage:
        if args.release or args.verify or args.strict:
            parser.error("--stage is exclusive to runtime creation")
        prepare_launchers()
    inventory(args.release or PYTHON, release=bool(args.release) or args.strict, verify=args.verify)
    if not args.release:
        smoke_test()
