# -*- coding: utf-8 -*-
r"""对话核心（WebUI 与命令行共用）
================================================================
本文件既是模块也是脚本：
    · 被 WebUI 调用时用 ChatSession —— 加载一次、反复对话、可流式取字；
    · 直接运行时就是原来的命令行对话（保留给调试用，不是给用户的入口）。

用法（在工程根目录执行）：
    python code\chat.py model\chat_demo
    python code\chat.py model=model\chat_demo
    python code\chat.py model/chat_demo --once "你好"

可覆盖的配置键：model / temperature / top_k / max_new / repeat_penalty / chat_mode / device。
优先级：命令行显式 > properties\train\<模型名>.properties > 模型文件里存的 > 默认值。

交互命令：:q 退出、:p 看设置、:t 0.7 改温度、:n 200 改长度、:raw 切换续写/对话模式。
"""
import json
import os
import sys

for _s in ("stdout", "stderr"):
    try:
        getattr(sys, _s).reconfigure(encoding="utf-8", errors="replace",
                                     line_buffering=True, write_through=True)
    except (AttributeError, ValueError):
        pass

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import common                                                   # noqa: E402
import device_utils                                             # noqa: E402
from agent_workflow import character_stream                      # noqa: E402
from character_dialog import build_prompt, model_config, sample_text, sampling_settings

ROOT = common.find_root()
DEFAULT_MODEL = os.path.join(ROOT, "model", "chat_demo")


# ==================================================================
# 模型定义：统一在 code\model.py，这里只导入（不要再复制一份）
# ==================================================================
from model import GPT                                          # noqa: E402


def load_chat_props(model_path, config=None):
    r"""读对话设置：config 给了就按配置名读，否则按模型文件名猜同名配置。"""
    stem = (config or "").strip() or os.path.basename(os.path.normpath(model_path or ""))
    p = common.config_path(ROOT, stem)
    if not os.path.isfile(p):
        return {}, None
    return common.load_properties(p), p


class ChatSession:
    """一次加载、反复对话；reply_stream 逐字产出，供 WebUI 流式显示。"""

    def __init__(self, path=None, device=None, config=None):
        self.config_name = (config or "").strip()
        if self.config_name:
            # 按配置加载：模型路径由 properties 里的 model= 决定
            path, self.props = common.config_model(ROOT, self.config_name)
            if not path:
                raise FileNotFoundError(
                    f"配置 {self.config_name} 对应的权重不存在（检查 properties 里的 model=）")
        self.path = os.path.abspath(path or DEFAULT_MODEL)
        if not os.path.isdir(self.path):
            raise FileNotFoundError(f"找不到模型目录：{self.path}")
        self.device = device or device_utils.select_device()
        chars_path = os.path.join(self.path, "chars.json")
        try:
            with open(chars_path, encoding="utf-8") as f:
                self.chars = json.load(f)
        except (OSError, ValueError) as e:
            raise FileNotFoundError(f"模型目录缺少有效的 chars.json：{chars_path}") from e
        meta_path = os.path.join(self.path, "meta.json")
        self.config = {}
        if os.path.isfile(meta_path):
            with open(meta_path, encoding="utf-8") as f:
                self.config = model_config(json.load(f), self.chars)
        self.model = GPT.from_pretrained(self.path).to(self.device)
        # 没有 meta.json 时，从 HF config 补齐对话/采样需要的结构字段
        hf = self.model.net.config
        self.config["block_size"] = int(hf.n_positions)
        self.config.setdefault("n_layer", int(hf.n_layer))
        self.config.setdefault("n_head", int(hf.n_head))
        self.config.setdefault("n_embd", int(hf.n_embd))
        self.config.setdefault("chat_mode", True)
        self.stoi = {c: i for i, c in enumerate(self.chars)}
        self.model.eval()
        if self.config_name:
            self.props_path = common.config_path(ROOT, self.config_name)
        else:
            self.props, self.props_path = load_chat_props(self.path)
        self.params = {"temperature": 0.8, "top_k": 40, "max_new": 180,
                       **sampling_settings(self.config, self.props)}

    # ---- 信息与参数 ----
    def info(self):
        return {
            "path": self.path,
            "name": os.path.basename(os.path.normpath(self.path)),
            "device": self.device,
            "params_m": round(sum(p.numel() for p in self.model.parameters()) / 1e6, 2),
            "vocab": len(self.chars),
            "block_size": self.config.get("block_size"),
            "chat_mode": self.params["chat_mode"],
            "temperature": self.params["temperature"],
            "top_k": self.params["top_k"],
            "max_new": self.params["max_new"],
            "repeat_penalty": self.params["repeat_penalty"],
            "props": os.path.basename(self.props_path) if self.props_path else None,
            "config": self.config_name or None,
        }

    def set_params(self, **kw):
        for k, v in kw.items():
            if k == "chat_mode" and self.config.get("dialog_format") == "text":
                continue
            if k in self.params and v is not None:
                self.params[k] = common.coerce_like(v, self.params[k])
        return dict(self.params)

    # ---- 生成 ----
    def reply_stream(self, text, temperature=None, top_k=None, max_new=None, history=None,
                     repeat_penalty=None, on_reasoning=None):
        """每次由调用方传入会话历史，常驻进程不跨会话记忆。"""
        messages = [*(history or ()), {"role": "user", "content": text}]
        prompt, _ = build_prompt(messages, self.stoi, self.model.block_size, self.params["chat_mode"])
        if not prompt:
            raise ValueError("当前输入不含模型词表内的有效字符")
        options = self.params.copy()
        for key, value in (("temperature", temperature), ("top_k", top_k),
                           ("max_new", max_new), ("repeat_penalty", repeat_penalty)):
            if value is not None:
                options[key] = common.coerce_like(value, options[key])
        yield from character_stream(self.config_name or os.path.basename(self.path),
                                    self._sample_text, prompt, on_reasoning=on_reasoning, **options)

    def _sample_text(self, prompt, **options):
        yield from sample_text(self.model, prompt, self.stoi, self.chars, self.device, **options)

    def reply(self, text, **kw):
        return "".join(self.reply_stream(text, **kw)).rstrip()


# ==================================================================
# 命令行（调试用）
# ==================================================================
def _main(argv):
    cfg = dict(model=None, temperature=None, top_k=None, max_new=None, repeat_penalty=None,
               chat_mode=None, device=None)
    once = None
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--once":
            i += 1
            once = argv[i] if i < len(argv) else "你好"
        elif a in ("-h", "--help"):
            print(__doc__)
            return 0
        elif a == "--device":
            i += 1
            cfg["device"] = argv[i]
        elif a.startswith("-"):
            print(f"[用法] 不认识的参数：{a}（参数是 key=value 形式，例如 model=model/chat_demo）")
            return 2
        elif "=" in a:
            k, v = a.split("=", 1)
            if k in cfg:
                cur = cfg[k]
                if cur is None:
                    cfg[k] = v
                else:
                    try:
                        cfg[k] = type(cur)(v)
                    except ValueError:
                        cfg[k] = v
        else:
            cfg["model"] = a
        i += 1

    path = cfg["model"] or DEFAULT_MODEL
    path = common.resolve_path(ROOT, path)
    if not os.path.isdir(path):
        print(f"[错误] 找不到模型目录：{path}")
        print("       先训练一个：python code\\train.py --config properties\\train\\chat_demo.properties")
        return 1

    s = ChatSession(path, device=cfg["device"])
    over = {k: v for k, v in cfg.items() if k in s.params}
    s.set_params(**over)
    info = s.info()
    print(f"[模型] {info['path']} | 参数量 {info['params_m']}M | 词表 {info['vocab']} | 设备 {info['device']}"
          + ("" if info["chat_mode"] else " | 续写模式"))
    print(f"[采样] 温度={info['temperature']} top_k={info['top_k']} 长度={info['max_new']}"
          + (f"（来自 {info['props']}）" if info["props"] else "（模型配置/默认值）"))

    def respond(text, history=None):
        reasons = []
        reply = s.reply(text, history=history, on_reasoning=reasons.append)
        if reasons:
            print("思考>", "".join(reasons))
        return reply

    if once is not None:
        print("\n你  >", once)
        print("它  >", respond(once))
        return 0

    print("\n输入内容后回车，跟它对话。:q 退出，:p 看设置\n")
    history = []
    while True:
        try:
            line = input("你  > ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not line:
            continue
        if line in (":q", ":quit", ":exit"):
            break
        if line == ":p":
            info = s.info()
            print(f"     温度={info['temperature']} top_k={info['top_k']} "
                  f"长度={info['max_new']} 模式={'对话' if info['chat_mode'] else '续写'}")
            continue
        if line == ":raw":
            params = s.set_params(chat_mode=not s.params["chat_mode"])
            print(f"     模式 → {'对话' if params['chat_mode'] else '续写'}")
            history.clear()
            continue
        if line.startswith(":t"):
            s.set_params(temperature=float(line.split()[1]))
            print(f"     温度 → {s.params['temperature']}")
            continue
        if line.startswith(":n"):
            s.set_params(max_new=int(line.split()[1]))
            print(f"     长度 → {s.params['max_new']}")
            continue
        try:
            reply = respond(line, history)
        except ValueError as e:
            print(f"[提示] {e}")
            continue
        print("它  >", reply, "\n")
        if s.params["chat_mode"] and reply:
            history.extend([{"role": "user", "content": line}, {"role": "assistant", "content": reply}])
            history = history[-16:]
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
