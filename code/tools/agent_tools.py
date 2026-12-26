# -*- coding: utf-8 -*-
r"""Agent 内置工具。WebUI 在声明和执行时通过 MCP 核对工作区资源权限。

这里定义 Agent 和 QQ 可直接调用的工具：
    read_image             按指定路径读取本机图片
    ragflow_list_datasets  列出当前 RAGFlow 账户可访问的知识库
    ragflow_search         在 RAGFlow 知识库中检索相关片段
    ragflow_llm_search     先用 RAG 页选择的大模型改写问题，再检索 RAGFlow

检索工具只在 WebUI 进程能读到 RAGFlow API Key 环境变量时启用；检索走
code/rag/ragflow_client.py，不经过 MCP 进程。
"""
from copy import deepcopy
from io import BytesIO
import json
import os
from pathlib import Path
import stat
from struct import error as StructError

from PIL import Image

from core import cache_layout
from providers import openai_client
from rag import ragflow_client
from rag.rag_workflow import llm_retrieve

LOCAL_SERVER_ID = "__agent_local__"
READ_IMAGE = "read_image"
IMAGE_LIMIT = 12 * 1024 * 1024
IMAGE_FORMATS = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg",
                 "webp": "image/webp", "gif": "image/gif"}
IMAGE_TOOL = {
    "type": "function",
    "function": {
        "name": READ_IMAGE,
        "description": ("读取本机任意目录中的 PNG、JPEG、WebP 或 GIF 图片，返回图片和尺寸。"
                        "允许工作区外的绝对路径，相对路径以当前工作区为基准。单张最多 12 MiB，每步最多 4 张。"),
        "parameters": {"type": "object", "properties": {
            "file_path": {"type": "string", "description": "本机图片的绝对路径，或相对于工作区的路径（支持 ..）"}},
            "required": ["file_path"], "additionalProperties": False},
    },
}
LLM_TOOL_NAME = "ragflow_llm_search"
LOCAL_LABELS = {
    READ_IMAGE: "读取图片",
    "ragflow_list_datasets": "RAGFlow 知识库列表",
    "ragflow_search": "RAGFlow 知识库检索",
    LLM_TOOL_NAME: "RAGFlow 大模型检索",
}

DEFINITIONS = [
    {
        "type": "function",
        "function": {
            "name": "ragflow_list_datasets",
            "description": (
                "列出当前 RAGFlow 账户可访问的知识库（数据集）。"
                "当用户问有哪些知识库，或检索前不确定 dataset_ids 时，先调用此工具。"
            ),
            "parameters": {
                "type": "object",
                "properties": {},
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "ragflow_search",
            "description": (
                "在 RAGFlow 知识库中检索相关片段。用户询问公司制度、法律法规、"
                "产品文档、售后问答等知识库内容时使用。返回命中的片段、文档名和相似度；"
                "dataset_ids 可省略，省略时使用 RAG 页保存的默认知识库，未保存则检索"
                "当前账户全部知识库。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "question": {
                        "type": "string",
                        "description": "要检索的自然语言问题。",
                    },
                    "dataset_ids": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": ("可选的知识库 ID 列表。不确定时先调用 "
                                        "ragflow_list_datasets 获取。"),
                    },
                    "top_k": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 20,
                        "description": "返回片段数，默认 5。",
                    },
                },
                "required": ["question"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": LLM_TOOL_NAME,
            "description": (
                "使用 RAG 页选择的大模型先改写检索问题，再检索 RAGFlow "
                "知识库；适合用户问题较口语化、需要模型优化检索词时使用。"
                "返回前会用模型复核片段，过滤只共享关键词但主题不同的结果；"
                "需要先在 RAG 页选择并保存用于检索的 API 或 CLI 大模型。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "question": {
                        "type": "string",
                        "description": "要检索的自然语言问题。",
                    },
                    "dataset_ids": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": ("可选的知识库 ID 列表。不确定时先调用 "
                                        "ragflow_list_datasets 获取。"),
                    },
                    "top_k": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 20,
                        "description": "返回片段数，默认 5。",
                    },
                },
                "required": ["question"],
                "additionalProperties": False,
            },
        },
    },
]


def _image_header(raw):
    """只允许四种容器。Pillow 识别内容与校验结构，不转换、重编码或写出原图。"""
    formats = {"JPEG": "jpg", "PNG": "png", "GIF": "gif", "WEBP": "webp"}
    try:
        with Image.open(BytesIO(raw), formats=tuple(formats)) as image:
            width, height = image.size
            if not width or not height or width * height > 40_000_000:
                raise Image.DecompressionBombError()
            fmt = formats[image.format]
            # verify 对部分格式只检查头部，额外拒绝截断和错误的容器长度。
            if ((fmt == "jpg" and not raw.endswith(b"\xff\xd9"))
                    or (fmt == "png" and not raw.endswith(b"\x00\x00\x00\x00IEND\xaeB\x60\x82"))
                    or (fmt == "gif" and not raw.endswith(b";"))
                    or (fmt == "webp" and int.from_bytes(raw[4:8], "little") + 8 != len(raw))):
                raise OSError("图片容器不完整")
            image.verify()
            return fmt, width, height
    except Image.DecompressionBombError as exc:
        raise ValueError("图片尺寸无效或超过 4000 万像素") from exc
    except (OSError, ValueError, SyntaxError, EOFError, StructError) as exc:
        raise ValueError("图片格式不支持或文件损坏，仅支持 PNG、JPEG、WebP、GIF") from exc


def _image_path(path, workspace):
    """工作区只提供相对路径的基准，绝对路径可跨盘符。"""
    if not isinstance(path, str) or not path.strip() or "\0" in path:
        raise ValueError("请指定有效的图片路径 file_path")
    file = Path(os.path.expanduser(path))
    if not file.is_absolute():
        if not workspace or file.drive:
            raise ValueError("请提供完整的图片绝对路径，或设置工作区后使用相对路径")
        file = Path(workspace) / file
    if os.name == "nt" and file.drive.startswith("\\\\"):
        raise ValueError("请使用本机图片路径，不能读取网络或设备路径")
    file = Path(os.path.abspath(file))
    if (any(p.lower() in (".git", ".dlqq") or ":" in p or p.endswith((" ", "."))
            for p in file.parts[1:]) or
            getattr(os.path, "isreserved", lambda p: False)(str(file))):
        raise ValueError("不能读取受保护目录或特殊设备路径中的图片")
    if not cache_layout.safe_child(Path(file.anchor), file):
        raise ValueError("图片路径不能经过符号链接或目录联接")
    return file


def read_image(args, workspace, vision):
    if not vision:
        raise ValueError("当前模型未声明图片输入能力，请切换视觉模型或检查模型设置")
    file = _image_path(args.get("file_path"), workspace)
    before = file.stat()
    if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
        raise ValueError("图片必须是普通文件，不能是目录或硬链接")
    if before.st_size > IMAGE_LIMIT:
        raise ValueError("图片超过 12 MiB")
    with file.open("rb") as stream:
        if not os.path.samestat(before, os.fstat(stream.fileno())):
            raise ValueError("文件已变化，请重试")
        raw = stream.read(IMAGE_LIMIT + 1)
    if not raw or len(raw) != before.st_size:
        raise ValueError("图片为空或读取时发生变化")
    fmt, width, height = _image_header(raw)
    if file.suffix and IMAGE_FORMATS.get(file.suffix[1:].lower()) != IMAGE_FORMATS[fmt]:
        raise ValueError("图片扩展名与文件格式不符")
    summary = f"{file.name} · {IMAGE_FORMATS[fmt]} · {width}×{height} px · {len(raw)} 字节"
    return summary, fmt, raw


def available_definitions():
    """读取图片独立于 RAGFlow，具体模型的视觉能力由请求路由检查。"""
    cfg = ragflow_client.load_config()
    public = ragflow_client.public_config(cfg)
    tools = [IMAGE_TOOL]
    if public.get("env_ready"):
        tools.extend(DEFINITIONS)
    return deepcopy(tools)


def metadata():
    """给前端工具列表使用的名称、中文标签和说明。"""
    available = available_definitions()
    out = []
    for tool in available:
        fn = tool.get("function") or {}
        name = str(fn.get("name") or "")
        if not name:
            continue
        out.append({
            "name": name,
            "label": LOCAL_LABELS.get(name, name),
            "description": str(fn.get("description") or ""),
        })
    return out


def definitions_for(selected_names):
    """按前端勾选裁剪内置工具；selected_names 为 None 时返回全部可用工具。"""
    available = available_definitions()
    if selected_names is None:
        return available
    wanted = {str(x).strip() for x in selected_names if str(x).strip()}
    return [tool for tool in available
            if str((tool.get("function") or {}).get("name") or "") in wanted]


def execute(name, args):
    """执行内置工具，返回 (text, is_error)。"""
    args = args if isinstance(args, dict) else {}
    cfg = ragflow_client.load_config()
    try:
        if name == "ragflow_list_datasets":
            datasets = ragflow_client.list_datasets(cfg)
            return json.dumps({"datasets": datasets, "count": len(datasets)},
                              ensure_ascii=False, indent=2), False
        if name == LLM_TOOL_NAME:
            question = str(args.get("question") or "").strip()
            if not question:
                return f"{LLM_TOOL_NAME} 缺少 question 参数", True
            try:
                result = llm_retrieve(
                    question, dataset_ids=args.get("dataset_ids"),
                    top_k=args.get("top_k"), cfg=cfg, source="agent")
            except openai_client.OpenAIError as e:
                return f"大模型检索失败：{e}", True
            except (ValueError, RuntimeError, ragflow_client.RAGFlowError, OSError) as e:
                return f"大模型检索失败：{type(e).__name__}: {e}", True
            return json.dumps(result, ensure_ascii=False, indent=2), False
        if name == "ragflow_search":
            question = str(args.get("question") or "").strip()
            if not question:
                return "ragflow_search 缺少 question 参数", True
            dataset_ids = ragflow_client.retrieval_datasets(cfg, args.get("dataset_ids"))
            top_k = ragflow_client.retrieval_limit(args.get("top_k"))
            chunks = ragflow_client.retrieve(cfg, question, dataset_ids, top_k)
            return json.dumps({
                "question": question,
                "dataset_ids": dataset_ids,
                "chunks": chunks,
                "count": len(chunks),
            }, ensure_ascii=False, indent=2), False
    except ragflow_client.RAGFlowError as e:
        return f"RAGFlow 工具调用失败：{e}", True
    except (OSError, TypeError, ValueError) as e:
        return f"RAGFlow 工具执行失败：{type(e).__name__}: {e}", True
    return f"未知 Agent 内置工具：{name}", True
