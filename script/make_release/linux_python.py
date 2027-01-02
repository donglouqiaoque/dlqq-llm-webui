"""Linux 发行解释器。按依赖关系和 wheel 的 RECORD 选择文件，排除本地安装的训练包。"""
from base64 import urlsafe_b64encode
import csv
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sys
import sysconfig

import bundle_python as bundle
from packaging.utils import canonicalize_name


LIB = Path("lib") / f"python{sys.version_info.major}.{sys.version_info.minor}"
SITE = LIB / "site-packages"
PREFIX = Path(sys.prefix).resolve()


def requirements(with_mcp):
    pins, roots = bundle.requirements()
    pins = {k: v for k, v in pins.items() if not k.startswith("winrt-")}
    if with_mcp:
        pins.update(bundle.read_pins(bundle.HERE / "constraints-linux.txt"))
    else:
        pins.pop("bleak")
        roots = [r for r in roots if canonicalize_name(r.name) != "bleak"]
    return pins, roots


def regular(path):
    if path.resolve() != path or not path.is_file() or not path.stat().st_size:
        raise ValueError(f"缺失、为空或含链接的运行时文件：{path}")
    return path


def inventory(site, with_mcp, *, strict):
    packages, webui = bundle.resolve(site, strict=strict, requirements_data=requirements(with_mcp))
    rows, files = [], set()
    for key, (dist, license_id) in sorted(packages.items()):
        paths = list(bundle.owned_files(site, dist))
        hashes = {Path(entry): entry.hash for entry in dist.files}
        for record in paths:
            source = site / record
            if source.resolve() != source or record in files:
                raise ValueError(f"软链接或重复登记的依赖文件：{source}")
            expected = hashes[record]
            if expected:
                digest = urlsafe_b64encode(sha256(source.read_bytes()).digest()).decode().rstrip("=")
                if expected.mode != "sha256" or digest != expected.value:
                    raise ValueError(f"依赖文件与 RECORD 不符：{source}")
            files.add(record)
        credits, names = [], []
        for rel, original in sorted(bundle.legal_files(dist, paths).items()):
            text = regular(site / original).read_text(encoding="utf-8", errors="replace")
            names.append((SITE / original).as_posix())
            if len(rel.parts) == 1:
                for line in map(str.strip, text.splitlines()):
                    if re.match(r"^(?:copyright\s+(?:\(c\)|©|\d{4})|©\s*\d{4})", line, re.I) and line not in credits:
                        credits.append(line)
        if key in webui:
            author = bundle.attribution(site, dist, paths, credits)
            rows.append(dict(name=dist.name, version=dist.version, license=license_id,
                             copyright=credits, author=author, files=names,
                             source=f"https://pypi.org/project/{key}/{dist.version}/#files"))
    return packages, files, rows


def versions(packages):
    specs = [f"{dist.name}=={dist.version}" for _, (dist, _) in sorted(packages.items())]
    return f"Python {sys.version.split()[0]}\npackages {', '.join(specs)}\n"


def audit(runtime, with_mcp, *, release=False):
    if runtime / "python" != PREFIX or Path(sysconfig.get_path("purelib")) != PREFIX / SITE:
        raise ValueError("请使用待核对的 Linux 工程解释器")
    licenses = PREFIX / "licenses"
    if regular(PREFIX / LIB / "LICENSE.txt").read_bytes() != regular(licenses / "PYTHON-LICENSE.txt").read_bytes():
        raise ValueError("CPython 许可副本与解释器原文不符")
    packages, files, rows = inventory(PREFIX / SITE, with_mcp, strict=release)
    if json.loads(regular(licenses / "packages.json").read_text(encoding="utf-8")) != rows:
        raise ValueError("Linux WebUI 包、版本或许可清单与实际环境不一致")
    pins = bundle.read_pins(regular(licenses / "runtime-constraints.txt"))
    if any(pins.get(k) != v for k, v in requirements(with_mcp)[0].items()):
        raise ValueError("Linux runtime-constraints.txt 与发行约束不一致")
    version = regular(PREFIX / "VERSION.txt").read_text(encoding="utf-8")
    if version.splitlines()[0] != versions(packages).splitlines()[0]:
        raise ValueError("VERSION.txt 与当前 Python 版本不一致")
    if release:
        bundle.write_manifest(licenses, rows, True, platform="linux")
        actual = {p.relative_to(PREFIX / SITE) for p in (PREFIX / SITE).rglob("*") if p.is_file()}
        if actual != files or version != versions(packages) or pins != requirements(with_mcp)[0]:
            raise ValueError("发行 Python 中存在未登记的文件、版本或依赖")
    bundle.smoke_test(bluetooth=with_mcp)
    if with_mcp:
        from bleak.backends.bluezdbus.client import BleakClientBlueZDBus
    print(f"[核对] Python {sys.version.split()[0]}，{len(packages)} 个发行包，{len(rows)} 个 WebUI 包")


def copy_interpreter(target, install_prefix):
    # 只在发行副本内重定位 CPython 编译时的备用前缀。保持 ELF 长度和偏移不变。
    executable = (PREFIX / "bin/python3").resolve(strict=True)
    if executable.parent != PREFIX / "bin":
        raise ValueError("项目 Python 指向运行时之外")
    data = executable.read_bytes()
    config = sysconfig._get_sysconfigdata().copy()
    old, new = config["prefix"], str(install_prefix)
    if old == str(PREFIX) or old.endswith("/.runtime/linux/python"):
        token = b"\0" + os.fsencode(old) + b"\0"
        if token in data:
            value = b"\0" + os.fsencode(new) + b"\0"
            if len(value) > len(token) or data.count(token) != 1:
                raise ValueError("无法安全重定位 CPython 前缀，请使用按安装路径构建的解释器")
            data = data.replace(token, value.ljust(len(token), b"\0"))
    if os.fsencode(bundle.ROOT) in data:
        raise ValueError("解释器仍含工程构建路径，请核对 CPython 构建选项")
    binary = target / "bin/python3"
    binary.parent.mkdir(parents=True)
    binary.write_bytes(data)
    binary.chmod(0o755)
    # 构建参数可能包含绝对路径。重新生成发行环境需要的 sysconfig，省略编译目录。
    for key, value in config.items():
        if key in ("CONFIG_ARGS", "abs_builddir", "abs_srcdir", "COVERAGE_INFO", "COVERAGE_REPORT"):
            config[key] = ""
        elif isinstance(value, str):
            config[key] = value.replace(old, new)
    stdlib = PREFIX / LIB
    exclude = {"site-packages", "test", "tests", "idlelib", "tkinter", "venv",
               "turtledemo", "turtle.py", "__pycache__", "__phello__"}
    for folder, dirs, names in stdlib.walk():
        dirs[:] = [d for d in dirs if d not in exclude and not d.startswith("config-")]
        for name in names:
            if name in exclude or name.startswith(("_test", "_ctypes_test", "_tkinter", "_xxtest",
                                                    "xxlimited", "xxsubtype", "_sysconfigdata_")):
                continue
            if not name.endswith((".py", ".so", ".whl", ".css")) and name != "LICENSE.txt":
                continue
            source = folder / name
            if source.is_symlink():
                raise ValueError(f"拒绝标准库软链接：{source}")
            bundle.copy(source, target / source.relative_to(PREFIX))
    sysdata = target / LIB / (sysconfig._get_sysconfigdata_name() + ".py")
    sysdata.write_text(f"build_time_vars = {config!r}\n", encoding="utf-8")


def stage(target, install_prefix, with_mcp):
    copy_interpreter(target, install_prefix)
    site = PREFIX / SITE
    packages, files, rows = inventory(site, with_mcp, strict=False)
    for path in sorted(files):
        source, dest = site / path, target / SITE / path
        if len(path.parts) == 2 and path.name == "RECORD" and path.parent.name.endswith(".dist-info"):
            # 不带开发机上的 bin 命令和字节码，也不让 pip 误以为这些文件由发行包持有。
            # 供应商内嵌的 RECORD 本身有哈希，必须逐字节保留。
            dest.parent.mkdir(parents=True, exist_ok=True)
            with source.open(encoding="utf-8", newline="") as src, dest.open("w", encoding="utf-8", newline="") as dst:
                csv.writer(dst).writerows(row for row in csv.reader(src) if Path(row[0]) in files)
        else:
            bundle.copy(source, dest)
    licenses = target / "licenses"
    bundle.copy(target / LIB / "LICENSE.txt", licenses / "PYTHON-LICENSE.txt")
    constraints = "".join(f"{name}=={v}  # {lic}\n" for name, (v, lic) in sorted(requirements(with_mcp)[0].items()))
    (licenses / "runtime-constraints.txt").write_text(constraints, encoding="utf-8")
    bundle.write_manifest(licenses, rows, False, platform="linux")
    (target / "VERSION.txt").write_text(versions(packages), encoding="utf-8")
