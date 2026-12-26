# -*- coding: utf-8 -*-
r"""本地 CLI 文本推理。WebUI 按固定适配器名调用，不接收浏览器传入的命令。"""
import base64
import codecs
from concurrent.futures import ThreadPoolExecutor, wait
import errno
import json
import mimetypes
import os
from pathlib import Path
import queue
import re
import shutil
import signal
import subprocess
import tempfile
import threading
import time
import uuid

from core import cache_layout
from providers import cli_logs

DEFAULT_IDLE_SECONDS = 1800
OVERRIDES = "config/cli/model_overrides.json"


class _CodexEvents:
    """只转发公开的 JSONL 事件。工具参数仍由最终结果校验后交给宿主执行。"""
    def __init__(self, emit, structured):
        self.emit = emit
        self.structured = structured
        self.finished = set()
        self.native = {}
        self.answer = ""
        self.pending = {}
        self.reasoning_tokens = None
        self.usage = None
        self.failure = ""

    def __call__(self, line):
        if not line.startswith("{"):
            return
        try:
            event = json.loads(line)
        except ValueError:
            return
        if not isinstance(event, dict):
            return
        if event.get("type") in ("turn.failed", "error"):
            # 失败详情可能比日志末尾保留的 600 字符更长，保留错误码供宿主判断是否超窗。
            error = event.get("error") or event
            if isinstance(error, dict):
                self.failure = " ".join(str(error.get(k) or "") for k in ("code", "message")).strip()
            else:
                self.failure = str(error)
            return
        if event.get("type") == "turn.completed":
            # 推理用量和公开摘要独立上报。缺少统计时不能当作 0。
            usage = event.get("usage")
            if isinstance(usage, dict) and type(usage.get("input_tokens")) is int:
                # input_tokens 已包含缓存命中量，转成和 Chat Completions 一样的总输入口径。
                self.usage = {"prompt_tokens": usage["input_tokens"],
                              "completion_tokens": usage.get("output_tokens"),
                              "prompt_tokens_details": {"cached_tokens": usage.get("cached_input_tokens")}}
            tokens = usage.get("reasoning_output_tokens") if isinstance(usage, dict) else None
            if type(tokens) is int and tokens >= 0:
                self.reasoning_tokens = tokens
            return
        if not self.emit or event.get("type") not in ("item.started", "item.updated", "item.completed"):
            return
        item = event.get("item")
        if not isinstance(item, dict):
            return
        done = event["type"] == "item.completed"
        kind, uid = item.get("type"), str(item.get("id") or "")
        if uid and uid in self.finished:
            return
        if done and uid:
            self.finished.add(uid)
        text = item.get("text")
        if kind in ("reasoning", "agent_message"):
            if not done or not isinstance(text, str) or not text.strip():
                return
            if kind == "reasoning":
                self.emit("reasoning", {"text": text + "\n"})
            elif item.get("phase") == "commentary":
                self.emit("token", {"text": text, "commentary": True})
            else:
                self._answer(text)
        elif uid and kind in ("command_execution", "mcp_tool_call", "file_change", "web_search"):
            name = str(item.get("tool") or kind)
            if uid not in self.native:
                # 原生调用只做展示，负索引与宿主工具的非负索引分开。
                self.native[uid] = -1 - len(self.native)
                args = item.get("arguments") or {k: item[k] for k in ("command", "query", "changes") if k in item}
                self.emit("tool", {"name": name, "arguments": args, "index": self.native[uid]})
            if done:
                result = item.get("error") or item.get("result") or item.get("aggregated_output") or ""
                self.emit("tool_result", {"name": name, "index": self.native[uid],
                          "text": result if isinstance(result, str) else json.dumps(result, ensure_ascii=False),
                          "is_error": bool(item.get("error") or item.get("exit_code") or
                                           item.get("status") in ("failed", "declined"))})

    def _answer(self, text):
        calls = []
        if self.structured:
            try:
                message = json.loads(text)
            except ValueError:
                return
            if not isinstance(message, dict) or not isinstance(message.get("calls"), list):
                return
            text, calls = message.get("content"), message["calls"]
        if isinstance(text, str) and text and text != self.answer:
            self.answer = text
            self.emit("token", {"text": text})
        for index, call in enumerate(calls):
            if isinstance(call, dict) and call.get("name") and index not in self.pending:
                self.pending[index] = call["name"]
                self.emit("tool_pending", {"name": call["name"], "index": index})


def _split_cli_images(messages, *, estimate=False):
    """把消息里的 data URL 图片拆出来，文本消息改写成纯文本提示。"""
    clean = []
    images = []
    for message in messages or []:
        if not isinstance(message, dict):
            continue
        item = dict(message)
        content = item.get("content")
        if isinstance(content, list):
            parts = []
            for part in content:
                if not isinstance(part, dict):
                    continue
                if part.get("type") == "image_url":
                    image = part.get("image_url")
                    url = image.get("url") if isinstance(image, dict) else ""
                    if isinstance(url, str) and (url.startswith("data:image/") or
                                                 (estimate and url.startswith("dlqq-media://"))):
                        images.append(url)
                    parts.append({"type": "text", "text": "[图片]"})
                elif part.get("type") == "text":
                    parts.append({"type": "text",
                                  "text": str(part.get("text") or "")})
            item["content"] = parts
        clean.append(item)
    return clean, images


def _write_cli_images(folder, images):
    paths = []
    for index, data_url in enumerate(images or []):
        match = re.match(r"^data:(image/[^;]+);base64,(.+)$", data_url, re.S)
        if not match:
            continue
        mime, payload = match.group(1).lower(), match.group(2)
        try:
            raw = base64.b64decode(payload, validate=False)
        except (ValueError, TypeError):
            continue
        if not raw or len(raw) > 20 * 1024 * 1024:
            continue
        ext = mimetypes.guess_extension(mime) or ".png"
        path = Path(folder) / f"image-{index}{ext}"
        path.write_bytes(raw)
        paths.append(path)
    return paths


def _read_output(pipe, log, capture, lines_out=None):
    # read1 不等待换行；增量解码保留跨块 UTF-8、回车、退格和 ANSI 序列。
    decoder = codecs.getincrementaldecoder("utf-8")("replace")
    parts = []
    tail = ""
    pending = ""
    while raw := pipe.read1(16384):
        text = decoder.decode(raw)
        log.write(text)
        if lines_out:
            lines = (pending + text).split("\n")
            pending = lines.pop()
            for line in lines:
                lines_out.put(line.strip())
        if capture:
            parts.append(text)
        else:
            tail = (tail + text)[-600:]
    final = decoder.decode(b"", final=True)
    log.write(final)
    if lines_out:
        lines_out.put((pending + final).strip())
    return "".join(parts) + final if capture else (tail + final)[-600:]


def _write_prompt(pipe, prompt):
    try:
        with pipe:
            pipe.write(prompt)
    except OSError as exc:
        # Windows 在子进程提前关闭 stdin 时也可能报告 EINVAL。
        if not isinstance(exc, BrokenPipeError) and not (os.name == "nt" and exc.errno == errno.EINVAL):
            raise


def _run_logged(args, log, *, timeout, cwd=None, prompt=None, poll=None, catalog=False,
                on_line=None):
    # 生成命令的两个输出流接到同一管道，保留写入顺序。目录命令单独解析 stdout JSON。
    with subprocess.Popen(args, cwd=cwd, stdin=subprocess.PIPE if prompt is not None else subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE if catalog else subprocess.STDOUT,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                          start_new_session=os.name != "nt") as proc, ThreadPoolExecutor(max_workers=2) as io:
        # 管道线程只读日志；请求线程串行发送进度与心跳，避免并发写 SSE。
        lines = queue.SimpleQueue() if on_line else None
        output = io.submit(_read_output, proc.stdout, log, catalog, lines)
        other = None
        if catalog:
            other = io.submit(_read_output, proc.stderr, log, False)
        elif prompt is not None:
            other = io.submit(_write_prompt, proc.stdin, prompt)
        streams = [output, other] if other is not None else [output]
        started = time.monotonic()

        def remaining():
            # 探测命令有固定时限。生成只计子进程静默时间，SSE 心跳不重置它。
            if not timeout:
                return 1
            last = started if catalog else max(started, log.last_output)
            return max(0, last + timeout - time.monotonic())

        finished = False
        try:
            while not finished:
                interval = min(0.2 if on_line else 1, remaining())
                try:
                    proc.wait(timeout=interval)
                except subprocess.TimeoutExpired:
                    pass
                else:
                    # Unix 启动器可能先退出，子进程仍占用输出管道；继续检查取消和超时。
                    _, pending = wait(streams, timeout=min(interval, remaining()))
                    finished = not pending
                while lines is not None and not lines.empty():
                    on_line(lines.get_nowait())
                if not finished:
                    if poll and poll():
                        log.outcome = "已取消"
                        return None
                    if not remaining():
                        raise subprocess.TimeoutExpired(args, timeout)
        finally:
            if not finished:
                if os.name == "nt":
                    if proc.poll() is None:
                        proc.kill()
                else:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                proc.wait()
        if other is not None:
            other.result()
        return proc.returncode, output.result()


def _codex_path():
    if os.name != "nt":
        return shutil.which("codex")
    # npm 的 cmd 包装器会额外启动子进程，直接找原生程序以便停止生成。
    wrapper = shutil.which("codex.cmd")
    if wrapper:
        package = Path(wrapper).parent / "node_modules/@openai/codex"
        for folder in (package / "node_modules/@openai", package):
            for pattern in ("codex-win32-*/vendor/*/bin/codex.exe",
                            "codex-win32-*/vendor/*/codex/codex.exe",
                            "vendor/*/codex/codex.exe"):
                executable = next(folder.glob(pattern), None)
                if executable:
                    return str(executable)
    return shutil.which("codex.exe")


def codex_prompt(messages, tools):
    """估算与执行使用相同的宿主协议和序列化格式。"""
    request = {"messages": messages}
    instructions = "Answer the latest user message using the supplied conversation history."
    if tools:
        request["tools"] = tools
        instructions += (" Use only the listed host tools. To request a call, return its"
                         " name and JSON-encoded object arguments. Otherwise return the"
                         " answer in content with an empty calls array.")
    return instructions + "\n" + json.dumps(request, ensure_ascii=False)


def _codex_reply(executable, model, messages, tools, poll, effort, log, on_event=None,
                 images=None, context=None, idle_timeout=DEFAULT_IDLE_SECONDS):
    with tempfile.TemporaryDirectory(prefix="dlqq-cli-") as folder:
        answer = Path(folder) / "answer.txt"
        image_paths = _write_cli_images(folder, images)
        # 忽略用户配置时仍显式启用系统代理，让 Codex 自行处理 WebSocket 和 HTTP 回退。
        args = [executable, "exec", "--ephemeral", "--skip-git-repo-check",
                "--ignore-user-config", "--sandbox", "read-only", "--json",
                "-c", "features.respect_system_proxy=true",
                "-c", 'web_search="disabled"', "-o", str(answer)]
        for image_path in image_paths:
            args.extend(["--image", str(image_path)])
        if model:
            args.extend(["--model", model])
            # 具名模型来自启动检测的内置目录，复用完整元数据以跳过远程目录刷新。
            bundled = _codex_bundled_catalog
            if bundled and bundled[0] == executable:
                catalog_path = Path(folder) / "models.json"
                catalog_path.write_text(bundled[1], encoding="utf-8")
                args.extend(["-c", "model_catalog_json=" + json.dumps(str(catalog_path), ensure_ascii=False)])
        if context:
            args.extend(["-c", f"model_context_window={context}"])
        if effort:
            args.extend(["-c", "model_reasoning_effort=" + json.dumps(effort)])
        if getattr(on_event, "emit", on_event):
            # Agent 和 QQ 的时间线需要公开摘要。推理等级本身不会开启摘要。
            args.extend(["-c", 'model_reasoning_summary="auto"'])
        for feature in ("shell_tool", "unified_exec", "apps", "plugins", "hooks",
                        "computer_use", "browser_use", "multi_agent", "view_image",
                        "image_generation"):
            args.extend(["--disable", feature])
        if tools:
            call_schema = {"type": "object", "additionalProperties": False,
                           "properties": {"name": {"type": "string"},
                                          "arguments": {"type": "string"}},
                           "required": ["name", "arguments"]}
            schema = {"type": "object", "additionalProperties": False,
                      "properties": {"content": {"type": "string"},
                                     "calls": {"type": "array", "items": call_schema}},
                      "required": ["content", "calls"]}
            schema_path = Path(folder) / "response.json"
            schema_path.write_text(json.dumps(schema), encoding="utf-8")
            args.extend(["--output-schema", str(schema_path)])
        prompt = codex_prompt(messages, tools).encode("utf-8")
        log.write(f"[WebUI] 静默超时 {str(idle_timeout) + ' 秒' if idle_timeout else '已关闭'} · "
                  f"上下文 {context or 'CLI 默认'} · 遵循系统代理设置\r\n")
        try:
            result = _run_logged(args + ["-"], log, cwd=folder, prompt=prompt, poll=poll,
                                 timeout=idle_timeout, on_line=on_event)
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(f"Codex CLI 连续 {idle_timeout} 秒没有输出，已停止。"
                               "可在 CLI 页点击该模型调整静默超时，0 表示关闭。") from exc
        if result is None:
            return {}
        code, detail = result
        failure = getattr(on_event, "failure", "")[:600]
        if code:
            raise RuntimeError(f"Codex CLI 退出码 {code}：{failure or detail.strip()}")
        if not answer.is_file() or not (text := answer.read_text(encoding="utf-8").strip()):
            raise ValueError(f"Codex CLI 未返回回答：{failure}" if failure else "Codex CLI 未返回回答")
        if not tools:
            return {"content": text}
        result = json.loads(text)
        calls = []
        for index, call in enumerate(result["calls"]):
            if not isinstance(json.loads(call["arguments"]), dict):
                raise ValueError("Codex CLI 工具参数必须是 JSON 对象")
            calls.append({"index": index, "id": uuid.uuid4().hex, "type": "function",
                          "function": {"name": call["name"], "arguments": call["arguments"]}})
        return {"content": result["content"], "tool_calls": calls}


def _codex_login_status(executable):
    try:
        with cli_logs.call("Codex · login status") as log:
            # 原始登录输出可能包含账户或密钥，只保留登录结果。
            result = subprocess.run([executable, "login", "status"], stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            status = ("已登录" if result.returncode == 0 else
                      "未确认登录，请在同一账户的终端运行 codex login status")
            log.write(status + "\r\n")
            log.outcome = f"退出码 {result.returncode}"
            return status
    except (OSError, subprocess.TimeoutExpired):
        return "登录状态检测失败"


def _codex_models(executable):
    global _codex_bundled_catalog
    # 使用当前安装版本自带的目录，环境检测不发起模型请求。
    with cli_logs.call("Codex · debug models --bundled") as log:
        code, output = _run_logged([executable, "debug", "models", "--bundled"], log,
                                   timeout=8, catalog=True)
        if code:
            raise ValueError(f"无法读取模型目录（退出码 {code}），请确认 Codex 支持 debug models --bundled")
        rows = json.loads(output)["models"]
    out = []
    for row in rows:
        slug = row.get("slug") or ""
        if row.get("visibility") != "list" or not re.fullmatch(r"[\w.-]+", slug):
            continue
        title = row.get("display_name") or slug
        title = re.sub(r"^(GPT-[0-9.]+)-", r"\1 ", title, flags=re.I)
        efforts = [v["effort"] for v in row.get("supported_reasoning_levels") or []
                   if re.fullmatch(r"[a-z]+", v.get("effort") or "")]
        maximum = _positive(row.get("max_context_window"))
        context = _positive(row.get("context_window")) or maximum
        percent = _positive(row.get("effective_context_window_percent")) or 100
        modalities = row.get("input_modalities") or ["text"]
        out.append({"model": slug, "title": title, "context": context,
                    "detected_context": context, "max_context": maximum,
                    "context_percent": min(100, percent),
                    "output": _positive(row.get("max_output_tokens")),
                    "input_modalities": [v for v in ("text", "image") if v in modalities],
                    "thinking": {"supported": bool(efforts), "values": efforts}})
    _codex_bundled_catalog = (executable, output)
    return out


ADAPTERS = {"cli:codex": ("Codex", _codex_path, _codex_reply, _codex_login_status,
                          _codex_models)}
_catalog = None
_codex_bundled_catalog = None
_catalog_lock = threading.Lock()


def _positive(n):
    return n if type(n) is int and n > 0 else None


def _load_overrides():
    path = Path(cache_layout.path(OVERRIDES))
    if not cache_layout.safe_child(cache_layout.ROOT, path):
        raise ValueError("CLI 配置路径无效")
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError("CLI 模型配置格式错误")
    return data


def _configured(model, ov):
    if not isinstance(ov, dict) or ov.keys() - {
            "context", "output", "idle_timeout", "tool_use", "input_modalities", "reasoning_efforts"}:
        raise ValueError("CLI 模型设置字段无效")
    result = dict(model, overridden=bool(ov), idle_timeout=DEFAULT_IDLE_SECONDS)
    for key in ("context", "output"):
        if key in ov and not _positive(ov[key]):
            raise ValueError("上下文和输出预算必须是正整数")
    if "idle_timeout" in ov and (type(ov["idle_timeout"]) is not int or
                                 not 0 <= ov["idle_timeout"] <= 86400):
        raise ValueError("静默超时须为 0 到 86400 之间的整数秒")
    if "tool_use" in ov and ov["tool_use"] not in ("unknown", "none", "native"):
        raise ValueError("工具设置无效")
    if "input_modalities" in ov and ov["input_modalities"] not in (["text"], ["text", "image"]):
        raise ValueError("CLI 需要文本输入，可选图片")
    if "reasoning_efforts" in ov:
        efforts = ov["reasoning_efforts"]
        if efforts is not None:
            if not isinstance(efforts, dict) or not efforts:
                raise ValueError("请添加推理档位")
            for key, value in efforts.items():
                if (not isinstance(key, str) or not key.strip() or key in ("default", "__proto__")
                        or (value is not None and (not isinstance(value, str) or
                                                   not re.fullmatch(r"[\w.-]+", value)))):
                    raise ValueError("推理档位或 CLI 参数值无效")
        result["thinking"] = {"supported": bool(efforts), "values": list(efforts or {})}
    result.update(ov)
    context = result.get("context")
    if "context" in ov and model.get("max_context") and context > model["max_context"]:
        raise ValueError(f"超过 CLI 目录中的最大上下文 {model['max_context']}")
    result["context_source"] = "manual" if "context" in ov else "detected" if context else "unknown"
    result["context_default"] = not context
    result["output_default"] = not result.get("output")
    result["usable_context"] = context * model.get("context_percent", 100) // 100 if context else None
    if "output" in ov and context and ov["output"] >= result["usable_context"]:
        raise ValueError("输出预算必须小于可用上下文")
    if result["tool_use"] != "native":
        result["capabilities"] = ["chat"]
    return result


def _providers(catalog, overrides):
    providers = []
    for provider in catalog:
        rows = []
        for model in provider["models"]:
            try:
                rows.append(_configured(model, overrides.get(model["name"], {})))
            except ValueError as exc:
                # 目录升级可能降低上限，保留原配置，允许用户修正或恢复。
                rows.append(dict(_configured(model, {}), override_error=str(exc)))
        providers.append(dict(provider, models=rows))
    return providers


def save_model(name, override):
    status()
    with _catalog_lock:
        model = next((m for tool in _catalog for m in tool["models"] if m["name"] == name), None)
        if not model:
            raise ValueError("请选择已检测到的 CLI 模型")
        _configured(model, override)
        data = _load_overrides()
        if override:
            data[name] = override
        else:
            data.pop(name, None)
        cache_layout.atomic_json(cache_layout.path(OVERRIDES), data, indent=2)
        return _providers(_catalog, data)


def status(refresh=False):
    global _catalog
    with _catalog_lock:
        if _catalog is not None and not refresh:
            return _providers(_catalog, _load_overrides())
        out = []
        for name, (label, locate, _, check, discover) in ADAPTERS.items():
            executable = locate()
            item = {"name": name, "label": label, "available": bool(executable), "models": []}
            if executable:
                item["login"] = check(executable)
                try:
                    for model in discover(executable):
                        item["models"].append(dict(model, name=name + "/" + model["model"],
                            label=f"{label}/{model['title']}（CLI）", backend="cli",
                            output_default=not model.get("output"), context_default=not model.get("context"),
                            tool_use="native", capabilities=["chat", "tools"]))
                except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError) as exc:
                    item["error"] = str(exc)
            else:
                with cli_logs.call(f"{label} · 环境检测") as log:
                    log.write("未找到可执行文件，请检查安装和 PATH\r\n")
                    log.outcome = "未安装或不在 PATH"
            out.append(item)
        _catalog = out
        # Persist public discovery results only. A new process always probes
        # the local executable before routing requests.
        if refresh:
            try:
                cache_layout.atomic_json(cache_layout.path("detection/cli.json"),
                                         {"tools": out, "checked_at": time.time()})
            except (OSError, ValueError):
                pass
        return _providers(out, _load_overrides())


def models():
    return [model for item in status() for model in item["models"]]


def model_info(name):
    adapter, _, slug = name.partition("/")
    if adapter not in ADAPTERS:
        raise ValueError("未知 CLI 工具")
    if name == adapter:
        # 旧会话只有提供方标识，继续使用当时的 CLI 默认模型。
        return {"label": ADAPTERS[adapter][0], "model": "", "thinking": {}}
    for item in models():
        if item["name"] == name:
            return item
    raise ValueError(f"CLI 模型 {slug} 不在当前目录中，请重新检测或选择模型")


def reply(name, messages, tools, poll, thinking=None, source="对话", on_event=None):
    info = model_info(name)
    label, locate, generate, _, _ = ADAPTERS[name.partition("/")[0]]
    with cli_logs.call(f"{source} · {label} exec · {info['model'] or '默认模型'}") as log:
        executable = locate()
        if not executable:
            raise ValueError(f"未找到 {label}，请在 CLI 页重新检测")
        messages, images = _split_cli_images(messages)
        if images and "image" not in info.get("input_modalities", ["text", "image"]):
            raise ValueError("该 CLI 模型未启用图片输入")
        if tools and info.get("tool_use") == "none":
            raise ValueError("该 CLI 模型未启用工具调用")
        for msg in messages:
            content = msg.get("content")
            if isinstance(content, list) and any(not isinstance(part, dict) or
                                                 part.get("type") != "text" for part in content):
                raise ValueError(f"{label} 当前只支持文本会话")
        try:
            effort = thinking if thinking in (info["thinking"].get("values") or []) else None
            if effort:
                effort = None if effort == "off" else (info.get("reasoning_efforts") or {}).get(effort, effort)
            events = _CodexEvents(on_event, bool(tools))
            response = generate(executable, info["model"], messages, tools, poll, effort, log,
                            on_event=events, images=images,
                            context=info.get("context") if info.get("context_source") == "manual" else None,
                            idle_timeout=info.get("idle_timeout", DEFAULT_IDLE_SECONDS))
            if response and events.usage:
                response["usage"] = events.usage
            if on_event and response:
                response["_sent_text"] = events.answer
                response["_sent_calls"] = events.pending
                response["_reasoning_tokens"] = events.reasoning_tokens
            return response
        except (BrokenPipeError, ConnectionResetError):
            raise
        except OSError as exc:
            # HTTP 处理器把 OSError 视为浏览器断线；CLI 启动失败应显示给用户。
            raise RuntimeError(f"{label} 运行失败：{exc}") from exc
