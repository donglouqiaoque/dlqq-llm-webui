# -*- coding: utf-8 -*-
r"""OpenAI 官方 API 的模型规格。只补全 /models 实际返回的 ID。"""
import re
from urllib.parse import urlsplit


def official(api):
    # 配置名可以任意修改，兼容接口也可能发布与 OpenAI 相同的模型名。
    return urlsplit(str((api or {}).get("base_url") or "")).hostname == "api.openai.com"


# https://developers.openai.com/api/docs/models
# 每行依次为上下文、最大输出、固定推理等级。off 在支持的模型上对应 none。
_FIXED = ("low", "medium", "high", "xhigh", "max")
_OPTIONAL = ("off",) + _FIXED
_PRO = ("medium", "high", "xhigh")
_LARGE = (1050000, 128000)
_STANDARD = (400000, 128000)
_RESPONSES = {
    "gpt-6.3-astra": (*_LARGE, _FIXED),
    "gpt-6.2-astra": (*_LARGE, _FIXED),
    "gpt-6.2-sol": (*_LARGE, _FIXED),
    "gpt-6.1-sol": (*_LARGE, _FIXED),
    "gpt-6.1-terra": (*_LARGE, _OPTIONAL),
    "gpt-6-astra": (*_LARGE, _FIXED),
    "gpt-6-sol": (*_LARGE, _OPTIONAL),
    "gpt-6-luna": (*_LARGE, _OPTIONAL),
    "gpt-5.6": (*_LARGE, _OPTIONAL),
    "gpt-5.6-sol": (*_LARGE, _OPTIONAL),
    "gpt-5.6-terra": (*_LARGE, _OPTIONAL),
    "gpt-5.6-luna": (*_LARGE, _OPTIONAL),
    "gpt-5.5": (*_LARGE, _OPTIONAL[:-1]),
    "gpt-5.5-pro": (*_LARGE, _PRO),
    "gpt-5.4": (*_LARGE, _OPTIONAL[:-1]),
    "gpt-5.4-pro": (*_LARGE, _PRO),
    "gpt-5.4-mini": (*_STANDARD, _OPTIONAL[:-1]),
    "gpt-5.4-nano": (*_STANDARD, _OPTIONAL[:-1]),
    "gpt-5.3-codex": (*_STANDARD, _FIXED[:-1]),
    "gpt-5.2-pro": (*_STANDARD, _PRO),
    "gpt-5.2": (*_STANDARD, _OPTIONAL[:-1]),
    "gpt-5.1": (*_STANDARD, _OPTIONAL[:-2]),
}
_CHAT = {
    "gpt-4.1": (1047576, 32768, ()),
    "gpt-4.1-mini": (1047576, 32768, ()),
    "gpt-4.1-nano": (1047576, 32768, ()),
    "gpt-4o": (128000, 16384, ()),
    "gpt-4o-mini": (128000, 16384, ()),
    "gpt-audio": (128000, 16384, ()),
    "gpt-audio-mini": (128000, 16384, ()),
    "gpt-audio-1.5": (128000, 16384, ()),
    "chat-latest": (*_STANDARD, ()),
}
_SEARCH = {
    "gpt-6.3-astra", "gpt-6.2-astra", "gpt-6.2-sol", "gpt-6.1-sol", "gpt-6.1-terra",
    "gpt-6-astra", "gpt-6-sol", "gpt-6-luna", "gpt-5.6", "gpt-5.6-sol",
    "gpt-5.6-terra", "gpt-5.6-luna", "gpt-5.5", "gpt-5.4", "gpt-5.4-mini",
}


def _base_id(name):
    return re.sub(r"-\d{4}-\d{2}-\d{2}$", "", name).removesuffix("-healthcare")


def responses(api, name):
    return official(api) and _base_id(name) in _RESPONSES


def native_search(name):
    return _base_id(name) in _SEARCH


def apply_profile(api, raw):
    """先采用上游明确返回的能力，缺省项按官方规格补充，手工设置在外层合并。"""
    model = dict(raw)
    if not official(api):
        return model
    name = str(model.get("name") or "")
    key = _base_id(name)
    spec = _RESPONSES.get(key) or _CHAT.get(key)
    model["output_field"] = "max_output_tokens" if key in _RESPONSES else "max_completion_tokens"
    if key.startswith("text-embedding-"):
        model["kind"] = "embedding"
    elif key.startswith(("gpt-image-", "dall-e-", "gpt-realtime", "gpt-live-", "tts-",
                         "omni-moderation", "text-moderation", "whisper-", "sora-")) or (
            key.startswith("gpt-") and ("-tts" in key or "transcribe" in key)):
        model["kind"] = "special"
    elif key == "gpt-5-search-api":
        # 搜索专用 Chat Completions 端点不挂载本地函数。
        model.update(kind="chat", tool_use="none", supports_tools=False)
        if model.get("context_default", True):
            model.update(context=200000, context_default=False, context_source="openai")
    if not spec:
        if model.get("kind") in ("embedding", "special"):
            model.update(tool_use="none", supports_tools=False)
        return model
    context, output, levels = spec
    model["kind"] = "chat"
    for field, value in (("context", context), ("output", output)):
        if not model.get(field) or model.get(field + "_default", True):
            model[field] = value
            model[field + "_default"] = False
            model[field + "_source"] = "openai_family" if key != name else "openai"
    if model.get("tool_use") in (None, "unknown"):
        model.update(tool_use="native", supports_tools=True)
    if not key.startswith("gpt-audio") and not model.get("modalities_detected"):
        model["input_modalities"] = ["text", "image"]
    thinking = model.get("thinking") or {}
    if not model.get("reasoning_efforts") and thinking.get("supported") is not False:
        model["reasoning_efforts"] = {
            level: (None if level == "off" else level) for level in levels
        } or None
        model["thinking"] = {"supported": bool(levels), "values": list(levels),
                             "default": "default", "mode": "effort" if levels else "unsupported"}
    return model


def supports_none(name):
    spec = _RESPONSES.get(_base_id(name))
    return bool(spec and "off" in spec[2])
