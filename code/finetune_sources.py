# -*- coding: utf-8 -*-
r"""本地微调配置、底座定位和启动前检查。WebUI 只读元数据，不导入 torch。"""
import importlib.metadata
import json
import os
from pathlib import Path
import re
from typing import Literal

from packaging.version import Version
from pydantic import BaseModel, ConfigDict, Field, ValidationError

# 训练扩展由环境页按需安装。和检查逻辑共用最低版本，避免悄悄切换 CPU/GPU 版 torch。
EXTENSIONS = {"peft": "0.22.0", "accelerate": "1.1.0", "gguf": "0.10.0", "sentencepiece": "0.2.0"}
WEIGHTS = ("model.safetensors", "model.safetensors.index.json",
           "pytorch_model.bin", "pytorch_model.bin.index.json")
CORPUS = {".txt", ".jsonl", ".ndjson", ".json"}
MODEL_LAYER = "application/vnd.ollama.image.model"


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, frozen=True,
                              allow_inf_nan=False)
    source: Literal["hf", "ollama"]
    base_model: str = Field(min_length=1)
    data_path: str = Field(min_length=1)
    output_name: str = Field(min_length=1, max_length=100)
    method: Literal["lora", "full"] = "lora"
    export: Literal["merged", "adapter"] = "merged"
    lora_rank: int = Field(default=8, ge=1, le=1024)
    lora_alpha: int = Field(default=16, gt=0)
    lora_dropout: float = Field(default=0.05, ge=0, lt=1)
    lora_targets: str = "all-linear"
    epochs: int = Field(default=1, ge=1, le=10000)
    max_steps: int = Field(default=0, ge=0)
    batch_size: int = Field(default=1, ge=1, le=4096)
    grad_accum: int = Field(default=4, ge=1, le=65536)
    max_length: int = Field(default=512, ge=2, le=1048576)
    learning_rate: float = Field(default=2e-4, gt=0, le=1)
    grad_checkpoint: bool = True
    device: Literal["auto", "cpu", "cuda"] = "auto"
    precision: Literal["auto", "fp32", "fp16", "bf16"] = "auto"
    seed: int = Field(default=1337, ge=0, le=2**32-1)


def parse_settings(values: dict) -> Settings:
    try:
        cfg = Settings.model_validate(values)
    except ValidationError as e:
        errors = (f"{'.'.join(map(str, x['loc']))} {x['msg']}" for x in e.errors())
        raise ValueError("微调参数有误：" + "，".join(errors)) from e
    name = cfg.output_name
    if (name.startswith(".") or name.endswith(".") or re.search(r'[<>:"/\\|?*]', name)
            or not name.isprintable() or getattr(os.path, "isreserved", lambda _: False)(name)):
        raise ValueError("输出名称请填写一个合法的目录名，不能包含路径")
    if cfg.method == "full" and cfg.export == "adapter":
        raise ValueError("全量微调只能导出完整模型")
    if cfg.method == "lora" and cfg.lora_targets != "all-linear":
        if any(not re.fullmatch(r"[\w.]+", v.strip()) for v in cfg.lora_targets.split(",")):
            raise ValueError("LoRA 目标层请填 all-linear 或用英文逗号分隔的模块名")
    if cfg.device == "cpu" and cfg.precision in ("fp16", "bf16"):
        raise ValueError("CPU 请使用 auto 或 fp32 精度")
    for value in (cfg.base_model, cfg.data_path):
        if not value.isprintable() or "://" in value or value.startswith(("\\\\", "//")):
            raise ValueError("仅支持本机路径或已下载的 Ollama 模型名")
    return cfg


def missing_deps(cfg: Settings, need_sentencepiece=False) -> list[str]:
    required = {"torch": "2.4.0", "transformers": "4.46.0", "numpy": "", "safetensors": ""}
    if cfg.method == "lora":
        required.update({k: EXTENSIONS[k] for k in ("peft", "accelerate")})
    if cfg.source == "ollama":
        required.update({k: EXTENSIONS[k] for k in ("accelerate", "gguf")})
    if need_sentencepiece:
        required["sentencepiece"] = EXTENSIONS["sentencepiece"]
    return missing_packages(required)


def missing_packages(required: dict[str, str]) -> list[str]:
    missing = []
    for package, minimum in required.items():
        try:
            version = importlib.metadata.version(package)
            if not minimum or Version(version) >= Version(minimum):
                continue
        except importlib.metadata.PackageNotFoundError:
            pass
        missing.append(package + (f">={minimum}" if minimum else ""))
    return missing


def _local(root, value) -> Path:
    path = Path(value).expanduser()
    path = (Path(root) / path).resolve()
    if path.drive.startswith("\\\\") or any(p.lower() in (".git", ".dlqq") for p in path.parts):
        raise ValueError("请使用本机普通模型或语料目录")
    return path


def _json(path: Path) -> dict:
    if path.stat().st_size > 32 * 1024 * 1024:
        raise ValueError(f"元数据文件过大：{path.name}")
    with path.open(encoding="utf-8-sig") as f:
        value = json.load(f)
    if not isinstance(value, dict):
        raise ValueError(f"需要 JSON 对象：{path.name}")
    return value


def ollama_store() -> Path:
    return Path(os.environ.get("OLLAMA_MODELS") or Path.home() / ".ollama" / "models").expanduser()


def _tag(rel: Path) -> str:
    parts = list(rel.parts)
    if parts[0] == "registry.ollama.ai":
        parts.pop(0)
        if parts[0] == "library":
            parts.pop(0)
    return "/".join(parts[:-1]) + ":" + parts[-1]


def local_models(root, source: str) -> list[str]:
    """只枚举下载目录，不调用 Ollama 服务，也不发起拉取。"""
    if source == "ollama":
        folder = ollama_store() / "manifests"
        return sorted(_tag(p.relative_to(folder)) for p in folder.glob("*/*/*/*")
                      if p.is_file() and not p.is_symlink())
    if source != "hf":
        raise ValueError("模型来源只允许 hf 或 ollama")
    models = Path(root) / "model"
    folders = [*models.glob("*/config.json"), *models.glob("finetune/*/config.json")]
    return sorted(p.parent.relative_to(root).as_posix() for p in folders
                  if not p.parent.name.startswith(".") and
                  any((p.parent / w).is_file() for w in WEIGHTS))


def _ollama_blob(name: str) -> Path:
    repo, sep, tag = name.rpartition(":")
    if not sep:
        repo, tag = name, "latest"
    parts = repo.split("/")
    if (not 1 <= len(parts) <= 3 or
            any(not re.fullmatch(r"[\w][\w.-]*", s) for s in [*parts, tag])):
        raise ValueError("请填写已下载的 Ollama 模型名（如 qwen3:0.6b）或本地 GGUF 文件路径")
    if len(parts) == 1:
        parts.insert(0, "library")
    if len(parts) == 2:
        parts.insert(0, "registry.ollama.ai")
    store = ollama_store()
    manifest = store.joinpath("manifests", *parts, tag)
    if not manifest.is_file():
        raise ValueError(f"未找到本机 Ollama 模型 {name}，请核对标签或 OLLAMA_MODELS")
    layers = _json(manifest).get("layers")
    if not isinstance(layers, list) or not all(isinstance(x, dict) for x in layers):
        raise ValueError("Ollama 模型清单缺少有效的 layers")
    kinds = [x.get("mediaType") for x in layers]
    if any(k in kinds for k in ("application/vnd.ollama.image.adapter",
                                "application/vnd.ollama.image.projector")):
        raise ValueError("暂不支持附加适配器或视觉投影层的 Ollama 模型，请提供纯文本底座")
    if kinds.count(MODEL_LAYER) != 1:
        raise ValueError("需要一个已下载的完整 GGUF 模型层，不支持云端或分片模型")
    layer = layers[kinds.index(MODEL_LAYER)]
    digest = str(layer.get("digest", ""))
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
        raise ValueError("Ollama 模型层 digest 格式不合法")
    blob = store / "blobs" / digest.replace(":", "-")
    if not blob.is_file() or (layer.get("size") and layer["size"] != blob.stat().st_size):
        raise ValueError("Ollama 模型层缺失或大小不匹配，请检查本地下载是否完整")
    return blob


def resolve_model(root, cfg: Settings) -> Path:
    if cfg.source == "ollama":
        value = cfg.base_model
        if (value.lower().endswith(".gguf") or Path(value).is_absolute()
                or Path(value).name.startswith("sha256-")):
            blob = _local(root, value)
        else:
            blob = _local(root, _ollama_blob(value))
        if not blob.is_file():
            raise ValueError(f"没有找到 GGUF 文件：{blob}")
        with blob.open("rb") as f:
            if f.read(4) != b"GGUF":
                raise ValueError("此模型文件不是 GGUF，无法通过 Transformers 微调")
        if re.search(r"-\d{5}-of-\d{5}\.gguf$", blob.name, re.I):
            raise ValueError("请先提供完整的单文件 GGUF")
        return blob

    folder = _local(root, cfg.base_model)
    if not (folder / "config.json").is_file():
        raise ValueError("请选择包含 config.json 和权重的本地 Hugging Face 目录")
    if (folder / "adapter_config.json").is_file():
        raise ValueError("请选择完整底座，不能把 LoRA 适配器目录作为底座")
    config = _json(folder / "config.json")
    if config.get("is_encoder_decoder") or config.get("quantization_config"):
        raise ValueError("HF 请使用未量化的因果语言模型，GGUF 请切换到 Ollama")
    weight = next((w for w in WEIGHTS if (folder / w).is_file()), "")
    if not weight:
        raise ValueError("目录中没有 model.safetensors、pytorch_model.bin 或其分片索引")
    if weight.endswith(".index.json"):
        shards = _json(folder / weight).get("weight_map")
        if not isinstance(shards, dict) or not shards:
            raise ValueError("HF 分片索引中没有 weight_map")
        if not all(isinstance(name, str) for name in shards.values()):
            raise ValueError("HF 权重分片索引必须指向文件名")
        for name in set(shards.values()):
            if (not isinstance(name, str) or Path(name).name != name or ":" in name
                    or not (folder / name).is_file()):
                raise ValueError("HF 权重分片缺失或文件名不合法")
    if not any((folder / f).is_file() for f in ("tokenizer.json", "tokenizer.model",
               "tokenizer_config.json", "vocab.json", "vocab.txt", "spiece.model", "chars.json")):
        raise ValueError("底座目录缺少本地分词器文件或本项目字符表 chars.json")
    return folder


def corpus_files(path: Path) -> list[Path]:
    if path.is_file() and path.suffix.lower() in CORPUS:
        return [path]
    files = []
    if path.is_dir():
        for folder, dirs, names in os.walk(path):
            dirs[:] = sorted(d for d in dirs if not d.startswith(".")
                             and not (Path(folder) / d).is_symlink())
            for name in sorted(names):
                item = Path(folder) / name
                if (not name.startswith(".") and item.suffix.lower() in CORPUS
                        and not item.is_symlink() and item.is_file()):
                    files.append(item)
    if not files:
        raise ValueError("语料路径不存在或没有可用的 TXT、JSONL、NDJSON、JSON 文件")
    return files


def output_dir(root, cfg: Settings) -> Path:
    folder = Path(root).resolve() / "model" / "finetune"
    target = folder / cfg.output_name
    if folder.resolve() != folder or os.path.lexists(target):
        raise ValueError(f"输出目录已存在或路径含链接，请更换输出名称：{target}")
    return target


def preflight(root, cfg: Settings) -> dict:
    """此检查和子进程共用。只看文件布局、清单与 GGUF 魔数，不加载权重。"""
    model = resolve_model(root, cfg)
    corpus = _local(root, cfg.data_path)
    target = output_dir(root, cfg)
    if any(p == target or p in target.parents for p in (model, corpus)):
        raise ValueError("输出目录不能位于底座或语料目录内")
    if model.is_dir() and (model == corpus or model in corpus.parents or corpus in model.parents):
        raise ValueError("底座与语料目录不能互相包含")
    files = corpus_files(corpus)
    needs_sp = (cfg.source == "hf" and not (model / "tokenizer.json").is_file()
                and any((model / f).is_file() for f in ("tokenizer.model", "spiece.model")))
    return {"model": str(model), "output": str(target), "corpus": str(corpus),
            "files": len(files), "missing": missing_deps(cfg, needs_sp)}
