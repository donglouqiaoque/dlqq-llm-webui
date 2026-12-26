# -*- coding: utf-8 -*-
r"""微调子进程。流式生成样本，更新真实底座或 LoRA，完成后一次发布结果。"""
from contextlib import nullcontext
from itertools import islice
import json
import math
from pathlib import Path
import random
import tempfile

from core import device_utils
from finetuning.finetune_data import CharTokenizer, IGNORE, collate, samples
from finetuning.finetune_sources import Settings, corpus_files, output_dir


def load_base(path: Path, source: str, dtype):
    from transformers import AutoModelForCausalLM, AutoTokenizer, __version__
    location = str(path.parent if source == "ollama" else path)
    local = {"local_files_only": True, "trust_remote_code": False}
    weights = {"weights_only": True}
    weights["dtype" if int(__version__.split(".")[0]) >= 5 else "torch_dtype"] = dtype
    if source == "ollama":
        # Ollama 的 sha256-* 文件没有 .gguf 后缀，给模型和分词器明确传相同的本地文件。
        local["gguf_file"] = path.name
        import transformers
        if hasattr(transformers, "GgufConfig"):
            weights["quantization_config"] = transformers.GgufConfig(dequantize=True)
        print("[模型] 将 GGUF 解量化为可训练权重，内存需求可能为原文件的数倍。", flush=True)
    if source == "hf" and (path / "chars.json").is_file():
        tokenizer = CharTokenizer(path)
    else:
        tokenizer = AutoTokenizer.from_pretrained(location, **local)
        # 另存后的分词器应能脱离原 Ollama 仓库单独加载。
        tokenizer.init_kwargs.pop("gguf_file", None)
    model = AutoModelForCausalLM.from_pretrained(location, **local, **weights)
    if isinstance(tokenizer, CharTokenizer) and len(tokenizer.chars) != model.config.vocab_size:
        raise ValueError("字符表与底座词表大小不一致")
    return model, tokenizer


def attach_lora(model, cfg: Settings):
    from peft import LoraConfig, TaskType, get_peft_model
    targets = cfg.lora_targets
    if targets != "all-linear":
        targets = [name.strip() for name in targets.split(",")]
    options = LoraConfig(task_type=TaskType.CAUSAL_LM, r=cfg.lora_rank,
                         lora_alpha=cfg.lora_alpha, lora_dropout=cfg.lora_dropout,
                         target_modules=targets)
    return get_peft_model(model, options)


def _batches(rows, size):
    batch = []
    for row in rows:
        batch.append(row)
        if len(batch) == size:
            yield batch
            batch = []
    if batch:
        yield batch


class FineTuneEngine:
    def __init__(self, root, cfg: Settings, plan: dict):
        self.root, self.cfg, self.plan = root, cfg, plan
        self.files = corpus_files(Path(plan["corpus"]))

    def initialize(self):
        import torch
        cfg = self.cfg
        torch.manual_seed(cfg.seed)
        self.device = device_utils.select_device(cfg.device)
        cuda = self.device == "cuda"
        bf16 = cuda and torch.cuda.is_bf16_supported()
        precision = cfg.precision
        if precision == "auto":
            precision = "bf16" if bf16 else ("fp16" if cuda else "fp32")
        if (precision == "bf16" and not bf16) or (precision == "fp16" and not cuda):
            raise ValueError(f"{self.device} 不支持所选的 {precision}，请改用 auto 或 fp32")
        print(f"[设备] {self.device} · {precision} · {cfg.method}", flush=True)
        self.dtype = {"fp32": torch.float32, "bf16": torch.bfloat16, "fp16": torch.float16}[precision]
        # 全量训练保留 FP32 主参数。LoRA 只对冻结底座降精度，PEFT 将适配器升到 FP32。
        base_dtype = self.dtype if cfg.method == "lora" else torch.float32
        print(f"[模型] 加载本地底座 {self.plan['model']}", flush=True)
        model, self.tokenizer = load_base(Path(self.plan["model"]), cfg.source, base_dtype)
        model.config.use_cache = False
        limit = getattr(model.config, "max_position_embeddings", None)
        self.limit = min(cfg.max_length, limit) if isinstance(limit, int) and limit > 1 else cfg.max_length
        if cfg.grad_checkpoint:
            model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
        if cfg.method == "lora":
            model = attach_lora(model, cfg)
        self.model = model.to(self.device)
        self.model.train()
        self.params = [p for p in self.model.parameters() if p.requires_grad]
        if not self.params:
            raise ValueError("未找到可训练参数，请检查 LoRA 目标层")
        trainable = sum(p.numel() for p in self.params)
        total = sum(p.numel() for p in self.model.parameters())
        print(f"[模型] 可训练参数 {trainable:,} / {total:,}（{trainable/total:.3%}）", flush=True)
        print(f"[数据] {len(self.files)} 个文件，实际序列上限 {self.limit}，"
              f"有效批量 {cfg.batch_size * cfg.grad_accum}", flush=True)
        self.optim = torch.optim.AdamW(self.params, lr=cfg.learning_rate)
        self.scaler = torch.amp.GradScaler("cuda", enabled=precision == "fp16")

    def _update(self, count, norm):
        import torch
        self.scaler.unscale_(self.optim)
        # 最后一组可能不满 grad_accum。按实际参与预测的 token 数归一，排除提示和填充。
        for p in self.params:
            if p.grad is not None:
                p.grad.mul_(norm / count)
        # FP16 的动态缩放器发现溢出时会跳过这次更新并降低缩放系数。
        scale = self.scaler.get_scale() if self.scaler.is_enabled() else None
        torch.nn.utils.clip_grad_norm_(self.params, 1.0, error_if_nonfinite=scale is None)
        self.scaler.step(self.optim)
        self.scaler.update()
        self.optim.zero_grad(set_to_none=True)
        return scale is None or self.scaler.get_scale() >= scale

    def epoch(self, epoch: int, step: int) -> int:
        import torch
        cfg = self.cfg
        pad = self.tokenizer.pad_token_id
        if pad is None:
            pad = self.tokenizer.eos_token_id or 0
        files = self.files.copy()
        random.Random(cfg.seed + epoch).shuffle(files)
        rows = samples(files, self.tokenizer, self.limit)
        norm = cfg.batch_size * self.limit * cfg.grad_accum
        first = step
        skipped = 0
        batches = _batches(rows, cfg.batch_size)
        while True:
            count, loss_sum = 0, 0.0
            for batch in islice(batches, cfg.grad_accum):
                values = collate(batch, pad)
                n = sum(v != IGNORE for row in values["labels"] for v in row[1:])
                if not n:
                    raise ValueError("微调样本缺少可预测的 token")
                inputs = {k: torch.tensor(v, dtype=torch.long, device=self.device)
                          for k, v in values.items()}
                amp = (nullcontext() if self.dtype == torch.float32
                       else torch.autocast(self.device, dtype=self.dtype))
                with amp:
                    loss = self.model(**inputs).loss
                value = loss.detach().item()
                if not math.isfinite(value):
                    raise ValueError("损失非有限值，请降低学习率或切换 fp32")
                self.scaler.scale(loss * (n / norm)).backward()
                loss_sum += value * n
                count += n
            if not count:
                break
            if not self._update(count, norm):
                skipped += 1
                print("[微调] FP16 梯度溢出，已下调缩放系数并跳过该批次。", flush=True)
                continue
            step += 1
            print(f"[微调] epoch={epoch}/{cfg.epochs} step={step} "
                  f"loss={loss_sum/count:.6f} tokens={count}", flush=True)
            if cfg.max_steps and step >= cfg.max_steps:
                break
        if step == first:
            if skipped:
                raise ValueError("本轮所有批次均出现梯度溢出，请切换 bf16 或 fp32")
            raise ValueError("没有生成可训练样本，请检查语料编码、字段和词表")
        return step

    def save(self, step: int) -> Path:
        cfg = self.cfg
        target = output_dir(self.root, cfg)
        target.parent.mkdir(parents=True, exist_ok=True)
        print(f"[保存] {cfg.export} → {target}", flush=True)
        self.optim = self.scaler = self.params = None
        model = self.model
        if cfg.grad_checkpoint:
            model.gradient_checkpointing_disable()
        model.config.use_cache = True
        model.eval()
        if cfg.export == "merged" and cfg.method == "lora":
            model = model.merge_and_unload(safe_merge=True)
        # 同一文件系统中先写完，再改名。中断或存盘失败时，最终目录不会指向半份模型。
        with tempfile.TemporaryDirectory(dir=target.parent, prefix=".export-") as staging:
            folder = Path(staging)
            model.save_pretrained(staging, safe_serialization=True)
            self.tokenizer.save_pretrained(staging)
            if cfg.export == "merged":
                if isinstance(self.tokenizer, CharTokenizer):
                    meta = Path(self.plan["model"]) / "meta.json"
                    if meta.is_file():
                        (folder / "meta.json").write_bytes(meta.read_bytes())
                else:
                    (folder / "Modelfile").write_text("FROM .\n", encoding="utf-8")
            # 不把绝对路径、训练文本写入可分发的说明文件。
            info = cfg.model_dump(exclude={"data_path", "base_model"})
            info.update(steps=step, effective_length=self.limit)
            (folder / "finetune.json").write_text(
                json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            output_dir(self.root, cfg)
            folder.rename(target)
        return target
