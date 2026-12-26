# -*- coding: utf-8 -*-
r"""把训练好的模型起成一个 OpenAI 兼容的 HTTP 服务（桥接服务）
================================================================
字符模型和 CLI 使用共用的 LangChain 模型接口。API、Ollama 通过流式链转发原始请求与响应。
工具定义可透传给上游，桥接服务不会执行客户端传入的工具。

供 DSH（或任何 OpenAI 兼容客户端）接入：DSH 侧只需要在界面里
「设置 → 模型 → 添加提供方 → 自定义提供方」，填上本服务的地址即可，不用改任何配置文件。

接口：
    GET  /health                 健康检查
    GET  /v1/models              模型清单（DSH 点「获取可用模型」时调它）
    POST /v1/chat/completions    对话（支持流式与非流式）
    POST /v1/embeddings          API 或 Ollama embedding 模型（float / base64）

模型来源包括本地配置、OpenAI 兼容 API、Ollama 和 CLI（Codex）。

本地字符模型的行为约定
    · 新字符对话模型接受开头的 system 消息，忽略 developer，旧模型沿用原提示格式。
    · 请求里的 tools / tool_choice / functions **一律忽略**（DSH 界面里没有关闭工具的
      开关，所以不能报错）；服务只返回普通文本，**永远不返回 tool_calls**；
      想让带 tools 的请求直接报错，就加 --reject-tools；
    · 多轮对话使用训练时的角色和回答标记，优先保留当前问题与完整的近几轮对话。
      可选思考单独通过 reasoning_content 返回，历史只使用最终回答。
    · 除此之外**不做任何过滤、打分或关键词匹配** —— 答成什么样是模型的事；
    · 只做基本对话，不支持图片。

用法（在工程根目录执行；一般由 WebUI 内部调用）：
    python code\http_server.py                     # 服务 properties\train\ 下所有能对上权重的配置
    python code\http_server.py --config dlqq_llm   # 只服务一个配置
    python code\http_server.py --port 49128 --device cpu
    python code\http_server.py --cli-model cli:codex/gpt-6.2-sol  # 额外发布一个 CLI 模型
模型清单和对话参数都来自 properties\train\<配置>.properties，不再扫 model\ 目录。
"""
import os
import sys
import json
import time
import base64
import struct
import uuid
import argparse
import socket
from contextlib import closing
from functools import partial
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

for _s in ("stdout", "stderr"):
    try:
        # 由 WebUI 拉起时 stdout 是管道，必须逐行刷新，否则日志要等缓冲区满了才出现
        getattr(sys, _s).reconfigure(encoding="utf-8", errors="replace",
                                     line_buffering=True, write_through=True)
    except Exception:
        pass

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from agent_workflow import character_stream
from character_dialog import build_prompt, display_prompt, model_config, sample_text, sampling_settings
from bridge_chain import BridgeEmbeddings, UpstreamError, chat_frames
import cache_layout
import common
from llm_models import CliChatModel, complete
import ollama_client as ollama                                  # noqa: E402
import openai_client                                            # noqa: E402
import cli_client                                               # noqa: E402
import device_utils                                             # noqa: E402


# ==================================================================
# 桥接服务必须有 torch；没有就直接报错退出，绝不自动换解释器
# ==================================================================
def _require_torch():
    try:
        import torch  # noqa: F401
        return
    except Exception as e:
        print(f"[错误] 当前解释器没有 torch：{sys.executable}")
        print(f"       {type(e).__name__}: {e}")
        print("       请在 WebUI「环境」页给项目 Python 安装 torch / transformers，"
              "或重新运行 script\\make_runtime\\make_runtime_env.ps1")
        sys.exit(1)


ROOT = common.find_root(HERE)
DEFAULT_MODEL = os.path.join(ROOT, "model", "chat_demo")
OPENAI_CONFIG_FILE = cache_layout.config("openai_apis.json")
OPENAI_APIS = []
OPENAI_MODELS = []
CLI_MODELS = []


def openai_model_id(api, model):
    return f"api:{api.get('id')}/{model}"


def cli_entry(model):
    raw = str(model or "")
    if not raw.startswith("cli:"):
        return None
    for entry in CLI_MODELS:
        if entry.get("name") == raw:
            return entry
    return None


def openai_entry(model):
    raw = str(model or "")
    if not raw.startswith("api:") or "/" not in raw[4:]:
        return None
    api_id, upstream = raw[4:].split("/", 1)
    for entry in OPENAI_MODELS:
        if entry["api"].get("id") == api_id and entry["model"] == upstream:
            return entry
    return None


# ==================================================================
# 模型：统一使用 code/model.py 的 transformers GPT2LMHeadModel，加载标准 HF 目录
# ==================================================================
def load_model(path, device=None):
    from model import GPT

    if not os.path.isdir(path):
        raise RuntimeError(f"找不到模型目录：{path}")
    chars_path = os.path.join(path, "chars.json")
    try:
        with open(chars_path, encoding="utf-8") as f:
            chars = json.load(f)
    except (OSError, ValueError) as e:
        raise RuntimeError(f"模型目录缺少有效的 chars.json：{chars_path}") from e
    C = {}
    meta_path = os.path.join(path, "meta.json")
    if os.path.isfile(meta_path):
        with open(meta_path, encoding="utf-8") as f:
            C = model_config(json.load(f), chars)
    model = GPT.from_pretrained(path)
    hf = model.net.config
    C["block_size"] = int(hf.n_positions)
    C.setdefault("n_layer", int(hf.n_layer))
    C.setdefault("n_head", int(hf.n_head))
    C.setdefault("n_embd", int(hf.n_embd))
    C.setdefault("chat_mode", True)
    if device is None:
        device = device_utils.select_device()
    model.eval().to(device)
    return model, chars, C, device


# ==================================================================
# 生成：把 messages 拼成提示词，逐字符采样
# ==================================================================
def read_model_props(path, config_name=""):
    stem = (config_name or "").strip() or os.path.basename(os.path.normpath(path))
    return common.load_properties(common.config_path(ROOT, stem))


class Engine:
    def __init__(self, path, device=None, config_name=""):
        self.model, chars, self.cfg, self.device = load_model(path, device)
        self.chars = chars
        self.stoi = {c: i for i, c in enumerate(chars)}
        self.block = self.cfg["block_size"]
        self.lock = threading.Lock()      # 同一时刻只跑一个生成，避免并发互相踩
        self.loaded = time.strftime("%Y-%m-%d %H:%M:%S")
        self.warned_tools = False         # 只在第一次遇到 tools 时提示一次
        self.config_name = config_name

        # 对话设置优先级：properties\train\<配置>.properties > 模型文件里存的 > 服务启动参数
        self.defaults = sampling_settings(self.cfg, read_model_props(path, config_name))
        self.chat_mode = self.defaults.pop("chat_mode")
        if "max_new" in self.defaults:
            self.defaults["max_chars"] = self.defaults.pop("max_new")

    def build_prompt(self, messages):
        return build_prompt(messages, self.stoi, self.block, self.chat_mode)

    # ---- 采样 ----
    def generate_stream(self, prompt, max_chars, temperature=0.8, top_k=40,
                        stop_on_user=True, *, on_reasoning=None, usage=None):
        """逐字符产出，供 HTTP 真流式使用。"""
        sample = partial(self._sample_text, usage=usage)
        yield from character_stream(self.config_name or "local", sample, prompt, max_chars=max_chars,
                                    temperature=temperature, top_k=top_k, stop_on_user=stop_on_user,
                                    on_reasoning=on_reasoning)

    def _sample_text(self, prompt, max_chars, temperature, top_k, stop_on_user, usage):
        with self.lock:
            yield from sample_text(self.model, prompt, self.stoi, self.chars, self.device,
                                   max_new=max(1, int(max_chars)), temperature=temperature,
                                   top_k=top_k, repeat_penalty=self.defaults["repeat_penalty"],
                                   chat_mode=self.chat_mode and stop_on_user, usage=usage)

    def generate(self, prompt, max_chars, temperature=0.8, top_k=40, stop_on_user=True,
                 *, on_reasoning=None, usage=None):
        """非流式路径只把最终回答拼入正文。"""
        return "".join(self.generate_stream(
            prompt, max_chars, temperature, top_k, stop_on_user,
            on_reasoning=on_reasoning, usage=usage)).rstrip()


# ==================================================================
# 配置清单 + 懒加载池
# ==================================================================
class ModelPool:
    """按需加载：/v1/models 只列配置名，不动显存；
    真正有对话请求进来才 from_pretrained 模型目录，并做 LRU 淘汰（默认只留一个在显存里）。"""

    def __init__(self, registry, device, max_loaded=1, extra_args=None):
        self.registry = dict(registry)
        self.device = device
        self.max_loaded = max(1, int(max_loaded))
        self.args = extra_args
        self.lock = threading.Lock()
        self.loaded = {}          # id -> Engine
        self.order = []           # LRU，最近用的在末尾
        self.hits = {}            # id -> 调用次数

    # ---- 清单 ----
    def ids(self):
        return sorted(self.registry)

    def path_of(self, mid):
        return self.registry.get(mid)

    def resolve(self, mid):
        """把请求里的 model 字段解析成 registry 里的 id。
        支持：完整 id、去扩展名的文件名、文件路径；大小写不敏感。"""
        if not mid:
            return None
        mid = str(mid).strip()
        if mid in self.registry:
            return mid
        base = os.path.splitext(os.path.basename(mid))[0]
        low = base.lower()

        def leaf(k):
            # id 可能是 "名字" 或 "目录/名字"，也可能带 @后缀
            return k.split("@")[0].split("/")[-1]

        for k in self.registry:
            if k == base or leaf(k) == base:
                return k
        for k in self.registry:
            if k.lower() == base.lower() or leaf(k).lower() == low:
                return k
        return None

    # ---- 加载 / 淘汰 ----
    def get(self, mid):
        with self.lock:
            eng = self.loaded.get(mid)
            if eng is not None:
                self.order.remove(mid)
                self.order.append(mid)
                self.hits[mid] = self.hits.get(mid, 0) + 1
                return eng

            path = self.registry.get(mid)
            if not path:
                raise KeyError(mid)

            # 先腾地方：超出上限就把最久没用的卸掉
            while len(self.loaded) >= self.max_loaded and self.order:
                old = self.order.pop(0)
                print(f"[卸载] {old}（显存/内存留给 {mid}）", flush=True)
                self.loaded.pop(old, None)
                _free_memory(self.device)

            print(f"[加载] {mid} ← {path}", flush=True)
            t0 = time.time()
            eng = Engine(path, self.device, mid)
            print(f"[加载] {mid} 完成：词表 {len(eng.chars)} | 上下文 {eng.block} 字 | "
                  f"{time.time() - t0:.1f}s", flush=True)
            self.loaded[mid] = eng
            self.order.append(mid)
            self.hits[mid] = self.hits.get(mid, 0) + 1
            return eng

    def status(self):
        return {
            "loaded": [{"id": m, "loaded_at": self.loaded[m].loaded,
                        "calls": self.hits.get(m, 0)} for m in self.order],
            "available": len(self.registry),
        }


def _free_memory(device=None):
    """卸模型后把缓存还给系统，避免下一个模型 OOM"""
    import gc
    gc.collect()
    try:
        device_utils.empty_cache(device or device_utils.select_device())
    except Exception:
        pass


# ==================================================================
# HTTP
# ==================================================================
class Handler(BaseHTTPRequestHandler):
    server_version = "dsh-local-gpt/1.0"
    protocol_version = "HTTP/1.1"

    def _send(self, code, payload, ctype="application/json"):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _err(self, code, message, err_type="invalid_request_error", param=None):
        self._send(code, {"error": {"message": message, "type": err_type,
                                    "param": param, "code": None}})

    def log_message(self, fmt, *args):
        print(f"  [{time.strftime('%H:%M:%S')}] {self.address_string()} {fmt % args}", flush=True)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        path = self.path.split("?")[0].rstrip("/") or "/"
        if path in ("/health", "/"):
            st = POOL.status()
            self._send(200, {"status": "ok", "models": st["available"],
                             "loaded": [x["id"] for x in st["loaded"]],
                             "device": POOL.device,
                             "cli_models": [x["name"] for x in CLI_MODELS],
                             "default": ARGS.default_model})
        elif path == "/v1/models":
            data = []
            for mid in POOL.ids():
                p = POOL.path_of(mid)
                try:
                    created = int(os.path.getmtime(p))
                except OSError:
                    created = int(time.time())
                data.append({"id": mid, "object": "model", "created": created,
                             "owned_by": "local"})
            for entry in OPENAI_MODELS:
                data.append({"id": openai_model_id(entry["api"], entry["model"]),
                             "object": "model", "created": int(time.time()),
                             "owned_by": "openai"})
            for entry in CLI_MODELS:
                data.append({"id": entry["name"], "object": "model",
                             "created": int(time.time()), "owned_by": "cli"})
            self._send(200, {"object": "list", "data": data})
        elif path.startswith("/v1/models/"):
            mid = urllib.parse.unquote(path[len("/v1/models/"):])
            entry = openai_entry(mid)
            if entry:
                self._send(200, {"id": mid, "object": "model",
                                 "created": int(time.time()), "owned_by": "openai"})
                return
            if cli_entry(mid):
                self._send(200, {"id": mid, "object": "model",
                                 "created": int(time.time()), "owned_by": "cli"})
                return
            if ollama.is_remote(mid):
                if getattr(ARGS, "no_ollama", False):
                    self._err(404, f"没有这个模型：{mid}", "model_not_found", "model")
                    return
                tag = ollama.model_tag(mid)
                if tag not in ollama.list_models(getattr(ARGS, "ollama_url", None)):
                    self._err(404, f"没有这个模型：{mid}", "model_not_found", "model")
                    return
                self._send(200, {"id": mid, "object": "model",
                                 "created": int(time.time()), "owned_by": "ollama"})
                return
            real = POOL.resolve(mid)
            if not real:
                self._err(404, f"没有这个模型：{mid}", "model_not_found", "model")
                return
            p = POOL.path_of(real)
            self._send(200, {"id": real, "object": "model",
                             "created": int(os.path.getmtime(p)), "owned_by": "local"})
        else:
            self._err(404, f"unknown path: {self.path}", "not_found")

    def do_POST(self):
        path = self.path.split("?")[0].rstrip("/")
        if path not in ("/v1/chat/completions", "/v1/embeddings"):
            self._err(404, f"unknown path: {self.path}（本服务支持 /v1/chat/completions 和 /v1/embeddings）",
                      "not_found")
            return
        try:
            n = int(self.headers.get("Content-Length") or 0)
            req = json.loads(self.rfile.read(n).decode("utf-8")) if n else {}
        except Exception as e:
            self._err(400, f"请求体不是合法 JSON：{e}")
            return

        if path == "/v1/embeddings":
            self.handle_embeddings(req)
            return

        if cli_entry(req.get("model") or ARGS.default_model):
            self.handle_cli(req)
            return

        if openai_entry(req.get("model")):
            self.handle_openai(req)
            return

        if ollama.is_remote(req.get("model")):
            self.handle_ollama(req)
            return

        self.handle_chat(req)

    def handle_embeddings(self, req):
        """OpenAI 兼容 embeddings：API 代理或 Ollama 原生 /api/embed。"""
        want = str(req.get("model") or "")
        entry = openai_entry(want)
        if entry:
            self.handle_openai_embeddings(req, entry)
            return
        if getattr(ARGS, "no_ollama", False):
            self._err(400, "Ollama 后端已关闭（--no-ollama）",
                      "unsupported_feature", "model")
            return
        if not ollama.is_remote(want):
            self._err(400, "本地模型不支持标准 embedding 接口；请使用 ollama/ 模型",
                      "unsupported_model", "model")
            return
        tag = ollama.model_tag(want)
        if not ollama.is_embedding_model(tag):
            self._err(400, f"这个模型不支持 embedding：{want}",
                      "unsupported_model", "model")
            return
        if req.get("encoding_format") == "base64":
            encoding_format = "base64"
        elif req.get("encoding_format") in (None, "", "float"):
            encoding_format = "float"
        else:
            self._err(400, "encoding_format 只能是 float 或 base64",
                      "invalid_request", "encoding_format")
            return

        raw_input = req.get("input")
        if isinstance(raw_input, str):
            inputs = [raw_input]
        elif isinstance(raw_input, list) and all(isinstance(x, str) for x in raw_input):
            inputs = raw_input
        else:
            self._err(400, "input 必须是字符串或字符串数组", "invalid_request", "input")
            return
        if not inputs or any(not x.strip() for x in inputs):
            self._err(400, "input 不能为空", "invalid_request", "input")
            return

        options = {}
        dimensions = req.get("dimensions")
        if dimensions is not None:
            if not isinstance(dimensions, int) or dimensions <= 0:
                self._err(400, "dimensions 必须是正整数", "invalid_request", "dimensions")
                return
            options["dimensions"] = dimensions

        embeddings = BridgeEmbeddings(tag, base=getattr(ARGS, "ollama_url", None), options=options)
        self._embed(embeddings, want, inputs, encoding_format, inputs)

    def handle_openai_embeddings(self, req, entry):
        if entry.get("kind") != "embedding":
            self._err(400, f"这个模型不是 embedding 模型：{req.get('model')}", "unsupported_model", "model")
            return
        raw = req.get("input")
        inputs = [raw] if isinstance(raw, str) else raw if isinstance(raw, list) else []
        embeddings = BridgeEmbeddings(entry["model"], api=entry["api"], options=req)
        self._embed(embeddings, req["model"], inputs, req.get("encoding_format") or "float", raw)

    def _embed(self, embeddings, want, inputs, encoding_format, raw):
        t0 = time.time()
        try:
            vectors = ([embeddings.embed_query(raw)] if isinstance(raw, str)
                       else embeddings.embed_documents(raw))
            tokens = embeddings.tokens
            dims = len(vectors[0]) if isinstance(vectors[0], list) else 0
            emit_event(t="embedding", model=want, count=len(inputs),
                       dimensions=dims, tokens=tokens,
                       ms=int((time.time() - t0) * 1000),
                       encoding=encoding_format,
                       input_preview=str(inputs[0] if inputs else "")[:160],
                       vector=vectors[0], vector_truncated=len(vectors) > 1)
            if embeddings.api is not None:
                self._raw(embeddings.status, "application/json; charset=utf-8", embeddings.body)
                return
            rows = []
            for i, vec in enumerate(vectors):
                if encoding_format == "base64":
                    raw = struct.pack("<%df" % len(vec), *vec)
                    embedding = base64.b64encode(raw).decode("ascii")
                else:
                    embedding = vec
                rows.append({"object": "embedding", "index": i,
                             "embedding": embedding})
            self._send(200, {
                "object": "list",
                "data": rows,
                "model": want,
                "usage": {"prompt_tokens": tokens, "total_tokens": tokens},
            })
        except UpstreamError as exc:
            self._err(exc.status, str(exc), "upstream_error")
        except OSError:
            pass
        except (ValueError, TypeError, struct.error) as exc:
            self._err(502, f"解析 embedding 响应失败：{exc}", "upstream_error")

    def _raw(self, status, content_type, body):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def handle_cli(self, req):
        """用 CLI 适配器回答对话请求；CLI 只返回最终文本，不支持工具调用。"""
        want = str(req.get("model") or ARGS.default_model or "")
        if not cli_entry(want):
            self._err(404, f"没有这个 CLI 模型：{want}", "model_not_found", "model")
            return

        messages = req.get("messages")
        if not isinstance(messages, list) or not messages:
            text = _last_user_text(req)
            if not text:
                self._err(400, "messages 里没有可用的用户消息", param="messages")
                return
            messages = [{"role": "user", "content": text}]
        user = _last_user_text(req)
        thinking = req.get("thinking")
        if isinstance(thinking, bool):
            thinking = "medium" if thinking else "off"
        elif thinking is not None:
            thinking = str(thinking).strip() or None

        t0 = time.time()
        cid = "chatcmpl-" + uuid.uuid4().hex[:24]
        created = int(time.time())
        emit_event(t="chat", phase="start", id=cid, model=want,
                   user=user, turns=1)
        try:
            model = CliChatModel(model=want, thinking=thinking, source="服务")
            answer = complete(model, messages).text
        except (BrokenPipeError, ConnectionResetError, OSError):
            return
        except (RuntimeError, ValueError) as exc:
            emit_event(t="chat", phase="error", id=cid, model=want,
                       error=str(exc))
            self._err(502, f"CLI 调用失败：{exc}", "upstream_error")
            return

        dt = time.time() - t0
        if answer:
            emit_event(t="chat", phase="delta", id=cid, model=want, text=answer)
        emit_event(t="chat", phase="done", id=cid, model=want, turns=1,
                   ms=int(dt * 1000), user=user, assistant=answer,
                   prompt_chars=0, stream=bool(req.get("stream")))
        print(f"  → [{want}] CLI 回答 {len(answer)} 字 | {dt:.2f}s", flush=True)

        if req.get("stream"):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            try:
                self._sse({"id": cid, "object": "chat.completion.chunk",
                           "created": created, "model": want,
                           "choices": [{"index": 0,
                                        "delta": {"role": "assistant"},
                                        "finish_reason": None}]})
                if answer:
                    self._sse({"id": cid, "object": "chat.completion.chunk",
                               "created": created, "model": want,
                               "choices": [{"index": 0,
                                            "delta": {"content": answer},
                                            "finish_reason": None}]})
                self._sse({"id": cid, "object": "chat.completion.chunk",
                           "created": created, "model": want,
                           "choices": [{"index": 0, "delta": {},
                                        "finish_reason": "stop"}]})
                self.wfile.write(b"data: [DONE]\n\n")
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            return

        self._send(200, {
            "id": cid,
            "object": "chat.completion",
            "created": created,
            "model": want,
            "choices": [{
                "index": 0,
                "message": {"role": "assistant", "content": answer},
                "finish_reason": "stop",
            }],
            "usage": {
                "prompt_tokens": len(user),
                "completion_tokens": len(answer),
                "total_tokens": len(user) + len(answer),
            },
        })

    def handle_openai(self, req):
        """把 OpenAI 兼容请求透明转发给配置的 OpenAI 兼容服务。"""
        want = str(req.get("model") or "")
        entry = openai_entry(want)
        if not entry:
            self._err(404, f"没有这个 API 模型：{want}", "model_not_found", "model")
            return
        if entry.get("kind") == "embedding":
            self._err(400, f"这个模型是 embedding 模型，不支持对话：{want}",
                      "unsupported_model", "model")
            return
        self._proxy(req, entry["model"], api=entry["api"])


    def handle_ollama(self, req):
        """把 OpenAI 兼容请求原样转给 Ollama。"""
        if getattr(ARGS, "no_ollama", False):
            self._err(400, "Ollama 后端已关闭（--no-ollama）", "unsupported_feature", "model")
            return

        want = str(req.get("model") or "")
        tag = ollama.model_tag(want)
        if not ollama.is_chat_model(tag):
            self._err(400, f"这个模型不支持对话：{want}",
                      "unsupported_model", "model")
            return
        self._proxy(req, tag, base=getattr(ARGS, "ollama_url", None))

    def _proxy(self, req, model, **provider):
        user = _last_user_text(req)
        want = req["model"]
        t0 = time.time()
        cid = "chat-" + uuid.uuid4().hex[:20]
        emit_event(t="chat", phase="start", id=cid, model=want, user=user, turns=1)
        parts, reasons = [], []
        try:
            with closing(chat_frames(req, model, **provider)) as frames:
                for frame in frames:
                    if frame.body is None:
                        self.send_response(frame.status)
                        self.send_header("Content-Type", frame.content_type)
                        self.send_header("Cache-Control", "no-cache")
                        self.send_header("Connection", "close")
                        self.send_header("Access-Control-Allow-Origin", "*")
                        self.end_headers()
                        continue
                    if frame.stream:
                        self.wfile.write(frame.body)
                        self.wfile.flush()
                    else:
                        self._raw(frame.status, frame.content_type, frame.body)
                        if not 200 <= frame.status < 300:
                            detail = frame.body[:300].decode("utf-8", errors="replace")
                            emit_event(t="chat", phase="error", id=cid, model=want,
                                       error=f"HTTP {frame.status}: {detail}")
                            return
                    for phase, text, target in (("delta", frame.text, parts),
                                                ("reasoning", frame.reasoning, reasons)):
                        if text:
                            target.append(text)
                            if frame.stream:
                                emit_event(t="chat", phase=phase, id=cid, model=want, text=text)
            emit_event(t="chat", phase="done", id=cid, model=want, turns=1,
                       ms=int((time.time() - t0) * 1000), user=user,
                       reasoning="".join(reasons), assistant="".join(parts),
                       prompt_chars=0, stream=bool(req.get("stream")))
        except UpstreamError as exc:
            emit_event(t="chat", phase="error", id=cid, model=want, error=str(exc))
            self._err(exc.status, str(exc), "upstream_error")
        except OSError:
            pass  # 客户端已断开，不再写入响应。

    def handle_chat(self, req):
        # DSH 是 agent 框架，请求里默认会带 tools；而界面里没有「关掉工具」的开关。
        # 所以这里**不能报错**，只能忽略 tools 字段，回一段普通文本、不返回 tool_calls。
        # 想恢复「直接拒绝」的行为，启动时加 --reject-tools。
        global WARNED_TOOLS
        if req.get("tools") or req.get("tool_choice") or req.get("functions"):
            if ARGS.reject_tools:
                self._err(400,
                          "本模型不支持工具调用（tools / tool_choice / functions）",
                          "unsupported_feature", "tools")
                return
            if not WARNED_TOOLS:
                WARNED_TOOLS = True
                n_tools = len(req.get("tools") or [])
                print(f"  [提示] 本请求带了 {n_tools} 个工具定义，已忽略 —— "
                      f"服务只会返回普通文本，不会返回 tool_calls", flush=True)

        # ---- 按请求里的 model 选模型；第一次用到才加载 ----
        want = req.get("model") or ARGS.default_model
        mid = POOL.resolve(want)
        if not mid:
            avail = ", ".join(POOL.ids()) or "(没有任何模型)"
            print(f"[404] 请求模型={want!r}，可用={avail}", flush=True)
            self._err(404, f"没有这个模型：{want}（可用：{avail}）",
                      "model_not_found", "model")
            return
        try:
            eng = POOL.get(mid)
        except Exception as e:
            self._err(500, f"加载模型 {mid} 失败：{e}", "model_load_error", "model")
            return

        model_id = mid
        prompt, turns = eng.build_prompt(req.get("messages"))
        if not prompt:
            self._err(400, "messages 里没有可用的用户消息", param="messages")
            return

        if ARGS.debug:
            self._dump_debug(req, prompt, turns)

        temperature = req.get("temperature")
        if temperature is None:
            temperature = eng.defaults.get("temperature", ARGS.temperature)
        else:
            temperature = float(temperature)
        top_k = req.get("top_k")
        if top_k is None:
            top_k = eng.defaults.get("top_k", ARGS.top_k)
        else:
            top_k = int(top_k)
        max_chars = req.get("max_tokens") or req.get("max_completion_tokens")
        if max_chars is None:
            max_chars = eng.defaults.get("max_chars", ARGS.max_chars)
        # 字符级模型：把「token 数」当成字符数，并夹在合理区间里
        max_chars = max(1, min(int(max_chars), ARGS.max_chars_cap))

        t0 = time.time()
        cid = "chatcmpl-" + uuid.uuid4().hex[:24]
        created = int(time.time())
        stop_on_user = (eng.chat_mode and not ARGS.no_stop_on_user)
        user_text = _last_user_text(req)
        emit_event(t="chat", phase="start", id=cid, model=model_id,
                   user=user_text, turns=turns, prompt_chars=len(prompt))
        reasons, usage = [], {}

        if req.get("stream"):
            def send_delta(delta):
                if not self._sse({"id": cid, "object": "chat.completion.chunk", "created": created,
                                  "model": model_id,
                                  "choices": [{"index": 0, "delta": delta, "finish_reason": None}]}):
                    raise BrokenPipeError()

            def reasoning(delta):
                reasons.append(delta)
                emit_event(t="chat", phase="reasoning", id=cid, model=model_id, text=delta)
                send_delta({"reasoning_content": delta})

            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            parts = []
            pending = ""
            gen = eng.generate_stream(prompt, max_chars, temperature, top_k,
                                      stop_on_user=stop_on_user, on_reasoning=reasoning, usage=usage)
            try:
                send_delta({"role": "assistant"})
                for ch in gen:
                    parts.append(ch)
                    pending += ch
                    if len(pending) >= 4:
                        emit_event(t="chat", phase="delta", id=cid, model=model_id,
                                   text=pending)
                        pending = ""
                    send_delta({"content": ch})
            except OSError as exc:
                emit_event(t="chat", phase="error", id=cid, model=model_id, error=f"生成流中断：{exc}")
                return
            finally:
                gen.close()
            if pending:
                emit_event(t="chat", phase="delta", id=cid, model=model_id, text=pending)
            text = "".join(parts).rstrip()
            self._sse({"id": cid, "object": "chat.completion.chunk", "created": created,
                       "model": model_id,
                       "choices": [{"index": 0, "delta": {}, "finish_reason": usage["finish_reason"]}]})
            try:
                self.wfile.write(b"data: [DONE]\n\n")
                self.wfile.flush()
            except OSError:
                pass  # 输出已完成，客户端可能已在 finish_reason 后关闭连接。
            dt = time.time() - t0
            print(f"  → [{model_id}] 轮数 {turns} | 提示 {len(prompt)} 字 | "
                  f"生成 {len(text)} 字 | {dt:.2f}s | stream", flush=True)
            emit_event(t="chat", phase="done", id=cid, model=model_id, turns=turns,
                       ms=int(dt * 1000), user=user_text, assistant=text, reasoning="".join(reasons),
                       prompt_chars=len(prompt), stream=True)
            return

        text = eng.generate(prompt, max_chars, temperature, top_k,
                            stop_on_user=stop_on_user, on_reasoning=reasons.append, usage=usage)
        reasoning_text = "".join(reasons)
        message = {"role": "assistant", "content": text}
        if reasoning_text:
            message["reasoning_content"] = reasoning_text
        dt = time.time() - t0
        print(f"  → [{model_id}] 轮数 {turns} | 提示 {len(prompt)} 字 | 生成 {len(text)} 字 | {dt:.2f}s", flush=True)
        emit_event(t="chat", phase="done", id=cid, model=model_id, turns=turns,
                   ms=int(dt * 1000), user=user_text, assistant=text, reasoning=reasoning_text,
                   prompt_chars=len(prompt), stream=False)

        self._send(200, {
            "id": cid,
            "object": "chat.completion",
            "created": created,
            "model": model_id,
            "choices": [{
                "index": 0,
                "message": message,
                "finish_reason": usage["finish_reason"],
            }],
            "usage": {
                "prompt_tokens": len(prompt),
                "completion_tokens": usage["completion_tokens"],
                "total_tokens": len(prompt) + usage["completion_tokens"],
            },
        })

    def _sse(self, obj):
        try:
            self.wfile.write(("data: " + json.dumps(obj, ensure_ascii=False) + "\n\n").encode("utf-8"))
            self.wfile.flush()
            return True
        except (BrokenPipeError, ConnectionResetError, OSError):
            return False

    def _dump_debug(self, req, prompt, turns):
        """--debug 时把客户端发来的消息与我拼出的提示词打出来，便于排查"""
        print("  ┌─ 调试 ─────────────────────────────────────────", flush=True)
        for m in req.get("messages") or []:
            role = m.get("role")
            text = m.get("content")
            if isinstance(text, list):
                text = "".join(p.get("text", "") for p in text if isinstance(p, dict))
            text = (text or "").replace("\n", "⏎")
            print(f"  │ {role:<10} {len(text):>5} 字 | {text[:160]}", flush=True)
        print(f"  │ 工具: {len(req.get('tools') or [])} 个 | stream={bool(req.get('stream'))} "
              f"| max_tokens={req.get('max_tokens') or req.get('max_completion_tokens')}", flush=True)
        readable = display_prompt(prompt).replace("\n", "⏎")
        print(f"  │ 拼出提示词（{turns} 轮 / {len(prompt)} token）：{readable}", flush=True)
        print("  └────────────────────────────────────────────────", flush=True)


ARGS = None
POOL = None
WARNED_TOOLS = False
EMIT_EVENTS = False


def _last_user_text(req):
    """取客户端消息里最后一条 user 的纯文本，供事件回显用。"""
    for m in reversed(req.get("messages") or []):
        if m.get("role") == "user":
            c = m.get("content")
            if isinstance(c, list):
                c = "".join(p.get("text", "") for p in c if isinstance(p, dict))
            return c or ""
    return ""


def emit_event(**kw):
    """给 WebUI 的事件行：stdout 打一行 `@@EV@@ {...}`，由读线程按前缀识别。"""
    if not EMIT_EVENTS:
        return
    try:
        print("@@EV@@ " + json.dumps(kw, ensure_ascii=False), flush=True)
    except (OSError, ValueError):
        pass


def main():
    global ARGS, POOL, EMIT_EVENTS, OPENAI_APIS, OPENAI_MODELS, CLI_MODELS
    _require_torch()
    ap = argparse.ArgumentParser(description="按配置文件把模型起成 OpenAI 兼容服务")
    ap.add_argument("--config", action="append", default=[],
                    help="只服务这些配置（properties 里的名字，可写多次）；默认全部")
    ap.add_argument("--openai-api", action="append", default=[],
                    help="只代理这些 OpenAI 兼容 API 配置 id（可写多次）；默认全部")
    ap.add_argument("--cli-model", action="append", default=[],
                    help="只代理这些 CLI 模型（例如 cli:codex/gpt-5.2，可写多次）；默认全部")
    ap.add_argument("--default-model", default=None,
                    help="请求没带 model 时用哪个配置；默认清单里第一个")
    ap.add_argument("--max-loaded", type=int, default=1,
                    help="同时留在显存里的模型数，默认 1（切模型就卸载上一个）")
    ap.add_argument("--host", default="127.0.0.1", help="监听地址，默认只绑本机")
    ap.add_argument("--port", type=int, default=49128, help="监听端口，默认 49128")
    ap.add_argument("--ollama-url", default=None,
                    help="Ollama 根地址；默认取环境变量 OLLAMA_URL，再退回 http://127.0.0.1:11434")
    ap.add_argument("--no-ollama", action="store_true", help="关闭 Ollama 代理，只服务本地模型")
    ap.add_argument("--device", default="auto",
                    choices=["auto", "cpu", "cuda", "xpu", "mps", "npu",
                             "hpu", "xla", "mtia"],
                    help="推理设备，默认 auto（自动选择可用加速器）")
    ap.add_argument("--temperature", type=float, default=0.8, help="默认温度")
    ap.add_argument("--top-k", type=int, default=40, help="默认 top_k")
    ap.add_argument("--max-chars", type=int, default=180, help="默认单次生成多少字符")
    ap.add_argument("--max-chars-cap", type=int, default=600,
                    help="单次生成字符数的硬上限（客户端要再多也不给）")
    ap.add_argument("--no-stop-on-user", action="store_true",
                    help="旧字符模型不按生成的下一轮中文前缀停止，专用结束符始终有效")
    ap.add_argument("--reject-tools", action="store_true",
                    help="带 tools 的请求直接返回 400（默认是忽略 tools 并正常回答）")
    ap.add_argument("--debug", action="store_true",
                    help="把客户端发来的消息与拼出的提示词打印出来（排查用）")
    ap.add_argument("--events", action="store_true",
                    help="每完成一次对话就往 stdout 打一行 @@EV@@ JSON（供 WebUI 显示会话）")
    ap.add_argument("--parent-pid", type=int, default=0,
                    help="父进程 pid；父进程退出时本进程自动退出（供 WebUI 调用）")
    a = ap.parse_args()

    # ---- 收集配置：每个配置一条，模型路径和对话参数都由 properties 决定 ----
    cfgs = common.chat_configs(ROOT)
    if a.config:
        want = {c.strip().lower() for c in a.config if c.strip()}
        cfgs = [c for c in cfgs if c["name"].lower() in want]
    reg = {c["name"]: c["path"] for c in cfgs}

    OPENAI_APIS = openai_client.load_apis(OPENAI_CONFIG_FILE)
    if a.openai_api:
        want_api = {str(x).strip() for x in a.openai_api if str(x).strip()}
        OPENAI_APIS = [x for x in OPENAI_APIS if x.get("id") in want_api]
    OPENAI_MODELS = []
    for api in OPENAI_APIS:
        try:
            infos = openai_client.list_model_infos(api)
        except Exception as e:
            print(f"[警告] API {api.get('name')} 模型检测失败：{type(e).__name__}: {e}")
            continue
        for info in infos:
            if info.get("kind") == "special":
                continue
            OPENAI_MODELS.append({"api": api, "model": info["name"],
                                  "kind": info.get("kind") or "chat"})

    # CLI 只有在明确指定或“全部模型”模式下才加载，避免只服务本地配置时
    # 额外启动 Codex 目录检测。
    CLI_MODELS = []
    if a.cli_model or (not a.config and not a.openai_api):
        try:
            discovered = cli_client.models()
        except Exception as e:
            discovered = []
            print(f"[警告] CLI 模型检测失败：{type(e).__name__}: {e}")
        if a.cli_model:
            wanted_cli = {str(x).strip() for x in a.cli_model if str(x).strip()}
            CLI_MODELS = [m for m in discovered if m.get("name") in wanted_cli]
            if not CLI_MODELS:
                print("[错误] --cli-model 指定的模型不在当前 Codex 目录中："
                      + "、".join(sorted(wanted_cli)))
                sys.exit(1)
        else:
            CLI_MODELS = discovered

    if not reg and not OPENAI_MODELS and not CLI_MODELS:
        print("[错误] 没有任何配置能对应到现成的权重，也没有可用的 OpenAI API 或 CLI 模型。")
        print("       检查 properties\\train\\<名字>.properties 里的 model=，")
        print("       它应指向 model\\<名字>\\（HF 标准目录）；也可以先训练一个。")
        sys.exit(1)

    ids = sorted(reg)
    if ids:
        default = a.default_model or ids[0]
        if default not in reg:
            hit = [k for k in ids if k.lower() == default.lower()]
            if not hit:
                print(f"[错误] --default-model 不是可用配置：{default}（可用：{', '.join(ids)}）")
                sys.exit(1)
            default = hit[0]
    elif OPENAI_MODELS:
        first = OPENAI_MODELS[0]
        default = a.default_model or openai_model_id(first["api"], first["model"])
    else:
        default = a.default_model or CLI_MODELS[0]["name"]
    a.default_model = default

    try:
        a.device = device_utils.select_device(a.device)
    except RuntimeError as e:
        print(f"[错误] {e}")
        sys.exit(1)

    ARGS = a
    EMIT_EVENTS = bool(getattr(a, "events", False))
    if getattr(a, "parent_pid", 0):
        common.start_parent_watchdog(a.parent_pid)
    POOL = ModelPool(reg, a.device, a.max_loaded, a)

    # 端口独占：allow_reuse_address 在 Windows 上允许多个进程绑同一端口，
    # 后起的实例看似启动成功，连接却被旧进程抢走/复位。关掉它，第二个实例
    # 会直接拿到 WinError 10048，而不是悄悄共享。
    class _ExclusiveServer(ThreadingHTTPServer):
        allow_reuse_address = False

        def server_bind(self):
            # Windows 独占绑定：别的进程（包括带 SO_REUSEADDR 的）不能再绑同一端口。
            if os.name == "nt":
                try:
                    self.socket.setsockopt(socket.SOL_SOCKET,
                                           socket.SO_EXCLUSIVEADDRUSE, 1)
                except (AttributeError, OSError):
                    pass
            super().server_bind()

    try:
        srv = _ExclusiveServer((a.host, a.port), Handler)
    except OSError as e:
        if getattr(e, "winerror", None) == 10048:
            print(f"[错误] 端口 {a.port} 已被占用：可能还有上一个服务进程没退出。")
            print("       先结束占用它的进程，或换一个端口（--port <其它端口>）再启动。")
        else:
            print(f"[错误] 无法监听 {a.host}:{a.port}：{e}")
        sys.exit(1)
    srv.daemon_threads = True

    print("=" * 68)
    print("  桥接服务：本地模型（OpenAI 兼容，多模型 + 懒加载）")
    print("=" * 68)
    print(f"[清单] 共 {len(ids)} 个本地配置（模型路径与对话参数都取自 properties，懒加载）")
    for mid in ids:
        p = reg[mid]
        try:
            mb = os.path.getsize(p) / 1e6
            mt = time.strftime("%m-%d %H:%M", time.localtime(os.path.getmtime(p)))
        except OSError:
            mb, mt = 0, "?"
        mark = "  ← 默认" if mid == default else ""
        print(f"       {mid:<24} {mb:>8.1f} MB  {mt}{mark}")
    if OPENAI_MODELS:
        print(f"[API] 共 {len(OPENAI_MODELS)} 个 OpenAI 兼容模型：")
        for entry in OPENAI_MODELS:
            api = entry["api"]
            mid = openai_model_id(api, entry["model"])
            mark = "  ← 默认" if mid == default else ""
            print(f"       {mid:<40} {api.get('name', '')}{mark}")
    if CLI_MODELS:
        print(f"[CLI] 共 {len(CLI_MODELS)} 个 CLI 模型：")
        for entry in CLI_MODELS:
            mid = entry["name"]
            mark = "  ← 默认" if mid == default else ""
            print(f"       {mid:<40} {entry.get('label', '')}{mark}")
    print(f"[设备] {device_utils.describe(a.device)} | 同时最多留 {a.max_loaded} 个模型在显存里")
    if not a.no_ollama:
        names = ollama.list_models(a.ollama_url)
        if names:
            print(f"[Ollama] {ollama.base_url(a.ollama_url)} | "
                  f"{len(names)} 个模型：{', '.join(ollama.model_id(n) for n in names)}")
        else:
            print(f"[Ollama] {ollama.base_url(a.ollama_url)} 未发现可用模型（服务仍可用本地模型）")
    print(f"[工具] " + ("带 tools 的请求直接返回 400（--reject-tools）"
                       if a.reject_tools else
                       "忽略请求里的 tools，只回普通文本，不返回 tool_calls"))
    print()
    print(f"  接口     http://{a.host}:{a.port}/v1")
    print(f"  模型清单 http://{a.host}:{a.port}/v1/models")
    print(f"  健康检查 http://{a.host}:{a.port}/health")
    print("  停止服务：在这个窗口按 Ctrl+C")
    print("=" * 68)

    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n[停止] 服务已退出")
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
