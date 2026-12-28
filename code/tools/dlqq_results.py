# -*- coding: utf-8 -*-
"""dlqq-mcp-server 的原生工具结果。识别依据来自握手、实际路由和返回对象。"""
import json

from tools.mcp_builtin import SERVER_INFO_NAME


_NAMES = {
    "read_file": "读取文件", "create_file": "创建文件", "overwrite_file": "覆盖文件",
    "append_file": "追加文件", "clear_file": "清空文件", "insert_text_in_file": "插入文本",
    "remove_lines_in_file": "删除行", "replace_lines_in_file": "替换行",
    "replace_text_in_file": "替换文本", "remove_text_in_file": "移除文本",
    "read_bin_file": "读取二进制文件", "write_bin_file": "写入二进制文件",
    "delete_file": "删除文件", "copy_file": "复制文件", "move_file": "移动文件",
    "rename_file": "重命名文件", "mdir": "创建目录", "mdirs": "创建多级目录",
    "delete_dir": "删除目录", "copy_dir": "复制目录", "move_dir": "移动目录",
    "rename_dir": "重命名目录", "list_dir_files": "列出目录", "list_dir_tree": "查看目录树",
    "search_file": "搜索文件", "search_dir": "搜索目录", "search_text_in_file": "文件内搜索",
    "search_text_in_dir": "目录内搜索", "replace_text_in_dir": "批量替换文本",
    "add_unicode_bom": "添加字节顺序标记", "remove_unicode_bom": "移除字节顺序标记",
    "read_office_file": "读取办公文档", "convert_office_file": "转换办公文档",
    "convert_image": "转换图片", "capture_screen": "截取屏幕", "zip": "压缩文件", "unzip": "解压文件",
    "workspace_get": "查看工作区", "get_cwd_path": "查看工作目录", "workspace_set": "设置工作区",
    "workspace_reset": "重置工作区", "workspace_permission_get": "读取工作区权限",
    "workspace_permission_set": "设置工作区权限", "get_mcp_version": "查看 MCP 版本",
    "get_tool_list": "查看工具列表", "mcp_refresh_tools": "刷新工具列表",
    "get_tools_env": "查看工具环境", "get_mcp_properties": "读取 MCP 配置",
    "set_mcp_properties": "修改 MCP 配置", "reset_mcp_properties": "重置 MCP 配置",
    "clear_mcp_cache": "清理 MCP 缓存", "clear_mcp_log": "清理 MCP 日志", "clear_mcp_data": "清理 MCP 数据",
    "get_current_time": "获取当前时间", "calculator_math": "数学计算",
    "calculator_programmer": "程序员计算", "calculator_function": "函数计算",
    "dialog_text": "文本输入框", "dialog_check": "确认对话框", "dialog_file_path": "选择文件",
    "deepseek_web_search": "联网搜索", "deepseek_web_fetch": "读取网页",
    "keyboard_type": "键盘输入", "keyboard_tap": "敲击按键", "keyboard_press": "按下按键",
    "keyboard_release": "松开按键", "keyboard_hotkey": "组合键", "keyboard_key_list": "查看可用按键",
    "mouse_get_position": "查询鼠标位置", "mouse_move": "移动鼠标", "mouse_click": "点击鼠标",
    "mouse_press": "按下鼠标", "mouse_release": "松开鼠标", "mouse_scroll": "滚动鼠标", "mouse_drag": "拖动鼠标",
    "wifi_interfaces": "查看无线网卡", "wifi_status": "查看无线网络状态", "wifi_scan": "扫描无线网络",
    "wifi_connect": "连接无线网络", "wifi_disconnect": "断开无线网络",
    "check_bluetooth_open": "检测蓝牙状态", "ble_scan": "扫描低功耗蓝牙设备",
    "ble_get_devices": "查看蓝牙设备", "ble_connect": "连接蓝牙设备", "ble_disconnect": "断开蓝牙设备",
    "ble_discover": "发现蓝牙服务", "ble_read": "读取蓝牙特征", "ble_write": "写入蓝牙特征",
    "ble_subscribe": "订阅蓝牙通知", "ble_unsubscribe": "取消蓝牙订阅", "ble_get_log": "查看蓝牙日志",
}
for _shell, _title in (("command", "命令"), ("powershell", "PowerShell"), ("pwsh", "PowerShell Core")):
    _NAMES.update({
        f"run_{_shell}": f"执行{_title}", f"get_{_shell}_list": f"查看{_title}任务",
        f"get_{_shell}_log": f"查看{_title}日志", f"kill_{_shell}": f"终止{_title}任务",
        f"clear_{_shell}_list": f"清理{_title}任务", f"refresh_{_shell}_list": f"刷新{_title}任务",
    })
for _source, _title in (("uart", "串口"), ("usb", "USB 设备")):
    _NAMES.update({
        f"{_source}_list": f"列出{_title}", f"{_source}_open": f"打开{_title}",
        f"{_source}_close": f"关闭{_title}", f"{_source}_send": f"发送{_title}数据",
        f"{_source}_get_log": f"查看{_title}日志",
    })
for _op, _title in {
    "build_project": "构建项目", "rebuild_project": "重新构建项目",
    "chip_erase": "擦除芯片", "chip_download": "烧录芯片", "erase_download": "擦除并烧录",
    "build_erase_download": "构建、擦除并烧录", "rebuild_erase_download": "重新构建、擦除并烧录",
    "run_project": "运行项目", "debug_project": "调试项目", "build_run_project": "构建并运行",
    "build_debug_project": "构建并调试", "rebuild_run_project": "重新构建并运行",
    "rebuild_debug_project": "重新构建并调试",
}.items():
    _NAMES[_op] = _title
    _NAMES[f"set_{_op.removesuffix('_project')}_script"] = f"设置{_title}脚本"

TOOL_LABELS = {"dlqq_" + key: title for key, title in _NAMES.items()}


def describe(client, name):
    """用户可修改服务器别名，模型侧工具名也可能被截短，二者都不能用来判断来源。"""
    if getattr(client, "server_name", "") != SERVER_INFO_NAME or not name.startswith("dlqq_"):
        return {}
    return {"dlqq_tool": name, "tool_label": TOOL_LABELS.get(name, name)}


def envelope(result, name):
    """仅接受原生 structuredContent。绝不从 content[].text 猜测或二次解析。"""
    if not isinstance(result, dict):
        return None
    obj = result.get("structuredContent")
    if (not isinstance(obj, dict) or obj.get("tool") != name
            or not isinstance(obj.get("success"), bool)
            or not isinstance(obj.get("code"), str) or not obj["code"].strip()
            or (obj["code"] == "SUCCESS") != obj["success"]
            or not isinstance(obj.get("data"), dict)
            or ("message" in obj and not isinstance(obj["message"], str))):
        return None
    failed = result.get("isError", not obj["success"])
    if not isinstance(failed, bool) or failed == obj["success"]:
        return None
    return obj


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _fit_prefix(length, fits):
    """依据序列化后的长度截取，避免换行、引号和反斜杠转义后超出预算。"""
    lo, hi = 0, length
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if fits(mid):
            lo = mid
        else:
            hi = mid - 1
    return lo


def web_excerpt(obj, limit):
    """裁剪联网模型输入。先保留来源和摘要，再将剩余空间分给各条正文。"""
    data = dict(obj["data"], truncated=True)
    view = {**obj, "data": data}
    results = data.get("results")
    first = {}
    if isinstance(results, list) and results:
        rows = [row.copy() if isinstance(row, dict) else row for row in results]
        first = rows[0] if isinstance(rows[0], dict) else {}
        for row in rows:
            if isinstance(row, dict) and isinstance(row.get("content"), str):
                del row["content"]
        keep = _fit_prefix(len(rows), lambda n: len(compact(
            {**view, "data": {**data, "results": rows[:n]}})) <= limit)
        data["results"] = rows[:max(1, keep)]
        if keep:
            bodies = [(row, original["content"]) for row, original in zip(data["results"], results)
                      if isinstance(original, dict) and isinstance(original.get("content"), str)]
            if bodies:
                def fit_bodies(size):
                    for row, text in bodies:
                        row["content"] = text[:size]
                    return len(compact(view)) <= limit

                size = _fit_prefix(limit, fit_bodies)
                if size:
                    fit_bodies(size)
                else:
                    for row, _ in bodies:
                        row.pop("content", None)
            return compact(view)
    for target, field in ((data, "content"), (view, "message"), (first, "summary"),
                          (first, "snippet"), (first, "title"), (data, "title"),
                          (data, "query"), (data, "url"), (first, "url")):
        original = target.get(field)
        if not isinstance(original, str):
            continue
        target[field] = ""
        available = limit - len(compact(view))
        if available >= 0:
            size = _fit_prefix(min(len(original), available),
                               lambda n: len(compact(original[:n])) - 2 <= available)
            target[field] = original[:size]
            return compact(view)
    return compact({"tool": obj["tool"], "success": obj["success"], "code": obj["code"],
                    "data": {"truncated": True, "untrusted": True}})


def history_excerpt(name, text, head, tail):
    """压缩已有来源标记的工具记录。保留状态与字段类型，永远不直接切割 JSON 字符串。"""
    if not isinstance(name, str) or not name.startswith("dlqq_"):
        return None
    try:
        obj = envelope({"structuredContent": json.loads(text)}, name)
    except (ValueError, RecursionError):
        return None
    if obj is None:
        return None
    limit = head + tail
    if name in ("dlqq_deepseek_web_search", "dlqq_deepseek_web_fetch"):
        return web_excerpt(obj, limit)

    data = obj["data"]
    data["truncated"] = True
    # 优先缩小最大的正文或列表，保留路径、行号、退出码和其他短字段。
    fields = [(data, key) for key, value in data.items() if isinstance(value, (str, list, dict))]
    if "message" in obj:
        fields.append((obj, "message"))
    fields.sort(key=lambda pair: len(compact(pair[0][pair[1]])), reverse=True)
    for target, key in fields:
        value = target.pop(key)
        if len(compact(obj)) > limit:
            continue

        def fit(size):
            if isinstance(value, str):
                end = size * tail // limit
                target[key] = (value[:size - end] + "\n[... tool result middle pruned ...]\n"
                               + (value[-end:] if end else ""))
            elif isinstance(value, list):
                target[key] = value[:size]
            else:
                target[key] = dict(list(value.items())[:size])
            return len(compact(obj)) <= limit

        size = _fit_prefix(min(len(value), limit), fit)
        if not size or not fit(size):
            target.pop(key, None)
        return compact(obj)
    return compact({"tool": name, "success": obj["success"], "code": obj["code"],
                    "data": {"truncated": True}})
