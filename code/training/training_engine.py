# -*- coding: utf-8 -*-
"""训练图的运行资源。张量、优化器和语料映射只属于本次训练进程。"""
import math
import random
from pathlib import Path
import uuid
import time

import numpy as np
import torch

from core import common, device_utils
from llm.llm_models import CharacterChatModel, complete
from local_model.character_dialog import TURN_END, build_prompt, format_metadata, sample_text, sampling_settings
from local_model.model import GPT, CHARS_FILE, META_FILE, write_json
from training import training_checkpoint as checkpoint
from training.training_data import IGNORE, TrainingData, qa_fraction


def lr_at(config, it):
    """返回第 it 步应该用的学习率。"""
    base = config["lr"]                           # 初始学习率
    warm = min(config["max_iters"], int(config["warmup_iters"]))            # 预热步数
    total = max(1, int(config["max_iters"]))      # 总步数（至少 1，防止除零）
    if warm > 0 and it < warm:                    # 预热阶段：从 0 线性升到 base
        return base * (it + 1) / warm
    if config["lr_decay"] != "cosine":            # 不衰减就一直是 base
        return base
    min_lr = base * float(config["min_lr_frac"])  # 退火终点
    span = max(1, total - warm - 1)                   # 预热之后还剩多少步
    t = min(1.0, max(0.0, (it - warm) / span))    # 归一化到 [0,1]
    return min_lr + 0.5 * (base - min_lr) * (1.0 + math.cos(math.pi * t))  # 余弦曲线



def _rng_state():
    state = {"python": random.getstate(), "torch": torch.get_rng_state()}
    state.update(device_utils.get_rng_state())
    return state


def _restore_rng(path):
    # 语料抽样使用由种子、步数和独立游标决定的 Generator，不需要反序列化 NumPy 对象。
    state = torch.load(path, map_location="cpu", weights_only=True)
    random.setstate(state["python"])
    torch.set_rng_state(state["torch"])
    device_utils.set_rng_state(state)


class TrainingEngine:
    def __init__(self, config):
        self.config = config
        self.out = Path(common.find_root()) / config["out_path"]
        self.accum = config["grad_accum"]
        self.tokens_done = 0
        self.answer_tokens = 0
        self.run_id = uuid.uuid4().hex

    def prepare(self):
        checkpoint.check_output(common.find_root(), self.out)
        self.candidate = checkpoint.resume_candidate(self.out) if self.config["resume"] else None
        self.data = TrainingData(self.config)
        if self.candidate:
            checkpoint.validate_resume(*self.candidate, self.data, self.config)

    def initialize(self):
        cfg = self.config
        random.seed(cfg["seed"])
        torch.manual_seed(cfg["seed"])
        self.device = device_utils.select_device()
        print(f"[设备] {device_utils.describe(self.device)}")
        self.amp = device_utils.supports_amp(self.device)
        print("[精度] " + ("bf16 混合精度" if self.amp else "fp32 单精度"))
        end_id = self.data.chars.index(TURN_END) if TURN_END in self.data.chars else None
        self.model = GPT(len(self.data.chars), cfg["block_size"], cfg["n_layer"],
                         cfg["n_head"], cfg["n_embd"], cfg["dropout"],
                         grad_checkpoint=cfg["grad_checkpoint"], end_token_id=end_id).to(self.device)
        params = sum(p.numel() for p in self.model.parameters())
        print(f"[模型] 参数量 {params/1e6:.2f} M")
        decay, no_decay = [], []
        for p in self.model.parameters():
            if p.requires_grad:
                (decay if p.dim() >= 2 else no_decay).append(p)
        self.opt = torch.optim.AdamW([{"params": decay, "weight_decay": cfg["weight_decay"]},
                                      {"params": no_decay, "weight_decay": 0.0}], lr=cfg["lr"])
        self.scheduler = torch.optim.lr_scheduler.LambdaLR(
            self.opt, lr_lambda=lambda step: lr_at(cfg, step) / max(float(cfg["lr"]), 1e-12))
        self.out.mkdir(parents=True, exist_ok=True)

    def resume(self):
        cfg = self.config
        if self.candidate:
            path, state = self.candidate
            step = state["global_step"]
            best = min(state["best_metric"], state["exported_best"])
            self.run_id = state["run_id"]
            self.model.load_weights(path)
            self.opt.load_state_dict(torch.load(path / "optimizer.pt", map_location="cpu", weights_only=True))
            self.scheduler.load_state_dict(torch.load(path / "scheduler.pt", map_location="cpu", weights_only=True))
            if self.scheduler.last_epoch != step:
                raise ValueError("断点学习率调度器与已完成的步数不匹配")
            # max_iters 可以加长。恢复时第一步也要采用当前训练长度下的学习率。
            for group in self.opt.param_groups:
                group["lr"] = lr_at(cfg, step)
            _restore_rng(path / "rng_state.pth")
            print(f"[续训] 已恢复 {path.name} 的权重、优化器、调度、采样游标与随机状态")
        else:
            step, best = 0, float("inf")
            print("[训练] 从零训练，模型随机初始化，字符表来自本次训练集")
        limit = cfg["batch_size"] * cfg["block_size"] * self.accum
        print(f"[训练] 每步最多 {limit:,} 个位置，速度按参与损失的目标字符计")
        if self.data.answer_weights("train"):
            if "text" in self.data.pools["train"]:
                print(f"[训练] 问答批次 {cfg['qa_ratio_start']:.0%} → {cfg['qa_ratio_end']:.0%}，"
                      f"在 {cfg['qa_ramp_start']:.0%} 进度起逐步过渡")
            print("[验证] 按回答损失选择最佳模型。错配损失差为错配减原题，正值表示原题更有帮助。")
        else:
            print("[验证] 纯正文续写，按正文损失选择最佳模型")
        print(f"[训练进度] step={step}/{cfg['max_iters']}", flush=True)
        self.started = time.monotonic()
        return step, best, bool(self.candidate)

    def _loss(self, batch):
        x, y = (torch.from_numpy(a).to(self.device) for a in batch)
        with device_utils.autocast(self.device, enabled=self.amp):
            return self.model(x, y)[1]

    def _score(self, batches):
        """每个有效目标的平均交叉熵，不能让最短的尾批和整批具有相同权重。"""
        total, count = 0.0, 0
        for batch in batches:
            n = int(np.count_nonzero(batch[1] != IGNORE))
            total += self._loss(batch).item() * n
            count += n
        if not count or not math.isfinite(total):
            raise ValueError("评估没有有效目标或损失不是有限数，已停止保存")
        return total / count

    @torch.no_grad()
    def evaluate(self):
        self.model.eval()
        out = {}
        try:
            for split in ("train", "val"):
                weights = self.data.answer_weights(split) or {"text": 1.0}
                out[split] = 0.0
                for family, fraction in weights.items():
                    loss = self._score(self.data.evaluation(split, family, fraction))
                    out[f"{split}_{family}"] = loss
                    out[split] += fraction * loss
            if "text" in self.data.pools["val"] and "val_text" not in out:
                out["val_text"] = self._score(self.data.evaluation("val", "text", .25))
            pairs = list(self.data.question_probe())
            if pairs:
                original, wrong = zip(*pairs)
                out["question_gap"] = self._score(wrong) - self._score(original)
        finally:
            self.model.train()
        out["elapsed"] = time.monotonic() - self.started
        return out

    def report(self, step, metrics, improved):
        elapsed = metrics["elapsed"]
        speed = self.tokens_done / elapsed if elapsed > 0 else 0
        mark = "  ← 已保存" if improved else ""
        lr = self.opt.param_groups[0]["lr"]
        detail = f" | 本次有效目标 {self.tokens_done:,}"
        if self.data.answer_weights("train"):
            share = self.answer_tokens / max(1, self.tokens_done)
            detail += f" | 回答目标 {self.answer_tokens:,} ({share:.1%})"
            if "text" in self.data.pools["train"]:
                detail += f" | 问答采样 {qa_fraction(self.config, step - 1):.0%}"
            for key, label in (("val_focus", "优先问答"), ("val_qa", "问答"), ("val_text", "正文")):
                if key in metrics:
                    detail += f" | {label} {metrics[key]:.4f}"
            if "question_gap" in metrics:
                detail += f" | 错配损失差 {metrics['question_gap']:+.4f}"
        print(f"  step {step:>6} | train {metrics['train']:.4f} | val {metrics['val']:.4f}{detail}"
              f" | 困惑度 {math.exp(metrics['val']):>7.1f} | {elapsed:>7.1f}s"
              f" | {speed:>6.0f} tok/s | lr {lr:.1e}{mark}", flush=True)

    def train_block(self, start, stop):
        """累积批次按有效目标数加权，右侧填充和问题都不影响梯度的归一化。"""
        last_report = time.monotonic()
        reported = False
        for step in range(start, stop):
            self.opt.zero_grad(set_to_none=True)
            batches = [self.data.batch(step, micro) for micro in range(self.accum)]
            counts = [int(np.count_nonzero(y != IGNORE)) for _, (_, y) in batches]
            total = sum(counts)
            for (_, batch), n in zip(batches, counts):
                (self._loss(batch) * (n / total)).backward()
            torch.nn.utils.clip_grad_norm_(self.model.parameters(), self.config["grad_clip"],
                                           error_if_nonfinite=True)
            self.opt.step()
            self.scheduler.step()
            self.tokens_done += total
            self.answer_tokens += sum(n for (family, _), n in zip(batches, counts) if family != "text")
            # 两次评估之间也能看到进度。仅读取计时器与已更新的步数，不同步 GPU 或额外计算损失。
            now = time.monotonic()
            if now - last_report >= 5:
                print(f"\r[训练进度] step={step + 1}/{self.config['max_iters']}", end="", flush=True)
                last_report, reported = now, True
        if reported:
            print(flush=True)

    def _save_model_dir(self, dest, meta, dtype=None):
        self.model.save_pretrained(dest, dtype=dtype)
        write_json(dest / CHARS_FILE, self.data.chars)
        write_json(dest / META_FILE, {**meta, "config": self.config,
                                      "chat_template": format_metadata(self.data.chars)})

    def save(self, step, best, kind):
        """完整状态写完再发布 trainer_state。新训练不覆盖或清理其他轮次的同名断点。"""
        meta = {"origin": checkpoint.ORIGIN, "run_id": self.run_id, "data_tag": self.data.tag,
                "global_step": step, "best_metric": best}
        folder = self.out / f"checkpoint-{step}"
        if folder.exists():
            folder = self.out / f"checkpoint-{step}-{uuid.uuid4().hex[:12]}"
        folder.mkdir()
        self._save_model_dir(folder, meta)
        torch.save(self.opt.state_dict(), folder / "optimizer.pt")
        torch.save(self.scheduler.state_dict(), folder / "scheduler.pt")
        torch.save(_rng_state(), folder / "rng_state.pth")
        digest = checkpoint.weight_digest(folder)
        if kind == "best":
            dtype = {"fp32": torch.float32, "fp16": torch.float16, "bf16": torch.bfloat16}
            self._save_model_dir(self.out, meta, dtype[self.config["save_dtype"]])
        every = self.config["save_every"]
        state = {**meta, "kind": kind, "periodic": bool(every and step % every == 0),
                 "positions": self.data.positions(), "weights_sha256": digest}
        write_json(folder / checkpoint.STATE, state)
        checkpoint.prune(self.out, self.run_id, self.config)
        if kind == "forced":
            print(f"  step {step:>6} | 定时存档", flush=True)

    def _sample(self, prompt):
        cfg = self.config
        stoi = {c: i for i, c in enumerate(self.data.chars)}
        chat = cfg["chat_mode"] and bool(self.data.answer_weights("train"))
        prefix, _ = build_prompt([{"role": "user", "content": prompt}], stoi, self.model.block_size, chat)
        if not prefix:
            return
        settings = sampling_settings(cfg, {})
        settings["chat_mode"] = chat
        yield from sample_text(self.model, prefix, stoi, self.data.chars, self.device, **settings)

    def sample(self, best):
        print(f"[训练] 完成，用时 {time.monotonic()-self.started:.1f}s，最佳验证损失 {best:.4f}")
        self.model.eval()
        chars = self.data.chars
        prompt = self.config["prompt"] or (
            "你好" if self.data.answer_weights("train") and all(c in chars for c in "你好")
            else next((c for c in chars if c.isalnum()), chars[0]))
        model = CharacterChatModel(model="training-preview", sample=self._sample)
        out = complete(model, [{"role": "user", "content": prompt}])
        print("\n===== 最后一步的采样预览，根目录保留验证最佳模型 =====")
        print(f"输入　{prompt}")
        if reasoning := out.additional_kwargs.get("reasoning_content"):
            print(f"思考　{reasoning}")
        print(f"生成　{out.text}")
