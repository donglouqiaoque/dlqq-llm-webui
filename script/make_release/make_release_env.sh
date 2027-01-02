#!/bin/bash
# 在工程内构建 Linux Debian 包。既不安装包，也不启动 WebUI。
set -euo pipefail

self=$(realpath -e -- "${BASH_SOURCE[0]}")
here=${self%/*}
root=$(realpath -e -- "$here/../..")
python="$root/.runtime/linux/python/bin/python3"
if [[ ! -f "$python" || ! -x "$python" ]]; then
    printf '[错误] 找不到可执行的 Linux 项目 Python：%s\n' "$python" >&2
    exit 1
fi
unset PYTHONHOME PYTHONPATH
export PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1
exec "$python" -I -B -X utf8 "$here/make_deb.py" "$@"
