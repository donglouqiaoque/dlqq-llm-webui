# -*- coding: utf-8 -*-
r"""字符模型共用的对话模板。每个边界在字符表中恰好占一个 ID。"""
import math
import re
import sys

CHAT_FORMAT = "dlqq-chat-v1"
SYSTEM, USER, TURN_END, ASSISTANT, REASONING, FINAL = "\x01\x02\x03\x04\x05\x06"
SPECIAL = {"<|system|>": SYSTEM, "<|user|>": USER, "<|assistant|>": ASSISTANT,
           "<|reasoning|>": REASONING, "<|final|>": FINAL, "<|end|>": TURN_END}
# 剥离保留控制字符和 JSON 里的孤立代理码位。可见的「<|user|>」等仍是普通文本。
_MARKER = re.compile("([" + "".join(SPECIAL.values()) + r"\ud800-\udfff])")
_DISPLAY = str.maketrans({char: name for name, char in SPECIAL.items()})


def clean_text(value):
    return _MARKER.sub("", value) if isinstance(value, str) else ""


def vocab_text(value, vocab):
    return "".join(c for c in clean_text(value) if c in vocab)


def display_prompt(prompt):
    return prompt.translate(_DISPLAY)


def has_template(vocab):
    return all(char in vocab for char in SPECIAL.values())


def format_metadata(chars):
    vocab = {c: i for i, c in enumerate(chars)}
    if not has_template(vocab):
        return {"format": "text"}
    return {"format": CHAT_FORMAT, "tokens": {name: vocab[c] for name, c in SPECIAL.items()}}


def model_config(meta, chars):
    """加载新导出模型时核对 ID。纯文本模型即使碰巧认识旧前缀的全部汉字也只续写。"""
    config = dict(meta.get("config") or {})
    if "chat_template" in meta:
        template = format_metadata(chars)
        if meta["chat_template"] != template:
            raise ValueError("meta.json 中的对话模板与 chars.json 不匹配，请使用同一次导出的模型文件")
        config["dialog_format"] = template["format"]
    return config


def reasoning_text(message):
    """只接受数据源明确分开的文本标注，不从回答或问题推断思考。"""
    for key in ("reasoning_content", "reasoning", "thinking", "think"):
        if value := clean_text(message.get(key)).strip():
            return value
    return ""


def system_prompt(text):
    return SYSTEM + text + TURN_END if text else ""


def question(text):
    return USER + text + TURN_END + ASSISTANT


def answer(text, reasoning=""):
    # 第一个目标让模型学习选择直接回答，或先输出已有标注、再切换到最终回答。
    return (REASONING + reasoning if reasoning else "") + FINAL + text + TURN_END


def trim_filtered_part(part):
    """限词表后再清理一次字段边缘。只处理模板已编码、且实际发生丢字的提示或回答。"""
    text = "".join(field.strip() for field in _MARKER.split(part))
    if text.startswith((REASONING, FINAL)):
        return text.replace(REASONING + FINAL, FINAL)
    text = text.replace(SYSTEM + TURN_END, "")
    if USER + TURN_END not in text and FINAL + TURN_END not in text:
        return text
    # 与推理一致，遇到失去正文的历史轮次就不再往前追溯。当前轮留给编码器判断。
    system, *turns = text.split(USER)
    start = 0
    for i, turn in enumerate(turns[:-1]):
        if turn.startswith(TURN_END) or turn.endswith(FINAL + TURN_END):
            start = i + 1
    return system + USER + USER.join(turns[start:])


def prompt_ranges(starts, length, budget):
    """按用户标记的位置裁剪提示。训练窗口与推理共用，返回至多两段切片。"""
    if length <= budget:
        return (slice(None),)
    if budget < 4 or not len(starts):
        return ()
    first, last = int(starts[0]), int(starts[-1])
    if length - last > budget:
        # 给 user、end、assistant 各留一个位置，剩下的预算分给当前问题的首尾。
        head = 1 + (budget - 3) // 3
        return (slice(last, last + head), slice(length - (budget - head), length))
    system = first if first + length - last <= budget else 0
    start = last
    for i in reversed(starts[:-1]):
        if system + length - i > budget:
            break
        start = int(i)
    return (slice(0, system), slice(start, length)) if system else (slice(start, length),)


def content_text(value):
    if isinstance(value, list):
        return "".join(p["text"] for p in value if isinstance(p, dict) and
                       p.get("type") in ("text", "input_text", "output_text") and
                       isinstance(p.get("text"), str))
    return value if isinstance(value, str) else ""


# 已有中文前缀权重只在推理时沿用原格式。训练和新词表不经过此分支。
_LEGACY = ("用户：", "助手：")


def _legacy_prompt(turns, text, block, vocab):
    user, assistant = _LEGACY
    if not all(c in vocab for c in user + "\n" + assistant):
        return text[-block:], 1
    prompt = user + text + "\n" + assistant
    if len(prompt) > block:
        head = block // 3
        prompt = prompt[:head] + prompt[-(block - head):]
    count = 1
    while len(turns) >= 2:
        (role, q), (reply_role, reply) = turns[-2:]
        if role != "user" or reply_role != "assistant" or not q.strip() or not reply.strip():
            break
        pair = user + q + "\n" + assistant + reply + (TURN_END if TURN_END in vocab else "") + "\n"
        if len(pair) + len(prompt) > block:
            break
        prompt = pair + prompt
        del turns[-2:]
        count += 2
    return prompt, count


def build_prompt(messages, stoi, block, chat_mode):
    """只保留最近的完整问答和本轮问题。过去的思考不重新送入上下文。"""
    if block is None:
        block = sys.maxsize  # 字符底座微调在分窗时再裁剪。
    turns, system = [], ""
    for item in messages or []:
        if not isinstance(item, dict):
            continue
        role = str(item.get("role", "")).lower()
        if role not in ("system", "user", "assistant"):
            continue
        clean = vocab_text(content_text(item.get("content")), stoi)
        if role == "system":
            if not turns and not system:
                system = clean.strip()
        else:
            turns.append((role, clean))
    while turns and turns[-1][0] != "user":
        turns.pop()
    if not turns or not turns[-1][1].strip():
        return "", 0
    text = turns.pop()[1]
    if not chat_mode:
        return text[-block:], 1
    if not has_template(stoi):
        return _legacy_prompt(turns, text, block, stoi)
    parts = [question(text.strip())]
    while len(turns) >= 2:
        (role, q), (reply_role, reply) = turns[-2:]
        if role != "user" or reply_role != "assistant" or not q.strip() or not reply.strip():
            break
        parts.append(question(q.strip()) + answer(reply.strip()))
        del turns[-2:]
    prefix = system_prompt(system) + "".join(reversed(parts))
    if len(prefix) > block:
        starts = [i for i, c in enumerate(prefix) if c == USER]
        prefix = "".join(prefix[s] for s in prompt_ranges(starts, len(prefix), block))
    return (prefix, 2 * prefix.count(USER) - 1) if prefix else ("", 0)


def response_parts(chars):
    """按专用 ID 解码。思考未闭合、被截断或达到长度上限时都不能落入正文。"""
    channel = None
    for char in chars:
        if char in (TURN_END, SYSTEM, USER, ASSISTANT):
            return
        if char == REASONING:
            if channel == "content":
                return
            channel = "reasoning_content"
        elif char == FINAL:
            channel = "content"
        else:
            # 训练初期可能跳过首标记。此时仍按普通回答展示。
            channel = channel or "content"
            yield channel, char


def _legacy_response(chars, stop_roles=True):
    """只处理新生成的字符。完整的下轮标记不外泄，正文中的“用户”和“助手”不截断。"""
    pending = ""
    tags = tuple("\n" + tag for tag in _LEGACY)
    for char in chars:
        if char == TURN_END:
            yield from pending
            return
        if not stop_roles:
            yield char
            continue
        pending += char
        if pending in tags:
            return
        while pending and not any(tag.startswith(pending) for tag in tags):
            yield pending[0]
            pending = pending[1:]
    # 达到生成上限时，不完整的角色前缀也可能是普通正文（如“用户”）。
    yield from pending


def sampling_settings(config, props):
    """统一解释本地字符模型的采样配置。未设置的值由调用入口提供。"""
    settings = {"chat_mode": True, "repeat_penalty": 1.0}
    for source in (config, props):
        if "chat_mode" in source:
            settings["chat_mode"] = str(source["chat_mode"]).strip().lower() in ("1", "true", "yes", "y", "on")
        for key, cast, minimum in (("max_new", int, 1), ("temperature", float, 0),
                                   ("top_k", int, 0), ("repeat_penalty", float, 1)):
            try:
                value = cast(source["chat_" + key])
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
            if value >= minimum and math.isfinite(value):
                settings[key] = value
    if config.get("dialog_format") == "text":
        settings["chat_mode"] = False
    return settings


def sample_text(model, prompt, stoi, chars, device, *, max_new, temperature, top_k,
                repeat_penalty=1.0, chat_mode=True, usage=None):
    """同一采样序列解码为正文和可选的独立思考增量。"""
    import torch
    from langchain_core.messages import AIMessageChunk

    ids = [stoi[c] for c in prompt]
    if not ids:
        raise ValueError("输入中没有当前词表可识别的字符")
    idx = torch.tensor([ids], dtype=torch.long, device=device)
    tokens = model.sample(idx, max_new, temperature, top_k, repeat_penalty)
    if usage is not None:
        usage.update(completion_tokens=0, finish_reason="stop")

    def decoded():
        # 标记也占用生成预算。在最后一个位置遇到结束符仍属于正常结束。
        for token in tokens:
            if usage is not None:
                usage["completion_tokens"] += 1
            yield chars[token]
        if usage is not None and usage["completion_tokens"] >= max_new:
            usage["finish_reason"] = "length"

    if not has_template(stoi):
        yield from _legacy_response(decoded(), chat_mode)
        return
    for channel, char in response_parts(decoded()):
        if channel == "content":
            yield char
        else:
            yield AIMessageChunk(content="", additional_kwargs={channel: char})
