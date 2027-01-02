#!/bin/bash
# 生成 Linux 托盘入口和站点图标。--check 只核对文件，不运行后端。
set -euo pipefail

fail() {
    printf '[错误] %s\n' "$1" >&2
    exit 1
}

check_only=0
for option in "$@"; do
    case "${option,,}" in
        --check) check_only=1 ;;
        -h|--help) printf '用法：%s [--check]\n' "$0"; exit 0 ;;
        ai|-ai|--ai|/ai|nopause|-nopause|--nopause|/nopause) ;;  # Linux 默认不暂停
        *) fail "未知参数：$option" ;;
    esac
done

self=$(realpath -e -- "${BASH_SOURCE[0]}")
src=${self%/*}
root=$(realpath -e -- "$src/../..")
out="$root/.runtime/linux"
python="$out/python/bin/python3"

for file in "$root/code/webui.py" "$root/code/web/linux_launcher.py" "$root/code/web/linux_tray.py" \
            "$src/start.sh.in" "$src/logo.ico" "$src/logo.png"; do
    [[ -f "$file" && -r "$file" && -s "$file" ]] || fail "缺少可读的源文件或文件为空：$file"
done
bash -n -- "$src/start.sh.in"

# 入口按实际位置找工程根，平台目录被重定向时会定位到错误的工程。
[[ ! -L "$root/.runtime" && ! -L "$out" ]] || fail "运行时目录为软链接，无法从入口定位工程：$out"
for file in "$out/start.sh" "$out/logo.ico" "$out/logo.png"; do
    [[ ! -L "$file" && ( ! -e "$file" || -f "$file" ) ]] || fail "输出位置不是普通文件：$file"
done

if (( ! check_only )); then
    mkdir -p -- "$out"
    # 先准备图标，再发布入口。重复生成时保留内容和权限均未变化的文件。
    install -C -m 0644 -- "$src/logo.ico" "$src/logo.png" "$out/"
    install -C -m 0755 -T -- "$src/start.sh.in" "$out/start.sh"
fi

[[ -x "$out/start.sh" ]] || fail "找不到可执行的启动脚本：$out/start.sh"
cmp -s -- "$src/start.sh.in" "$out/start.sh" || fail "启动脚本与模板不一致，请重新生成"
for icon in logo.ico logo.png; do
    cmp -s -- "$src/$icon" "$out/$icon" || fail "图标缺失或内容不一致：$out/$icon"
done
if [[ ! -f "$python" || ! -x "$python" ]]; then
    (( ! check_only )) || fail "找不到可执行的项目 Python：$python"
    printf '[提示] 启动前请准备项目 Python：%s\n' "$python" >&2
fi
printf '[完成] Linux 启动脚本和图标已核对：%s/start.sh\n' "$out"
