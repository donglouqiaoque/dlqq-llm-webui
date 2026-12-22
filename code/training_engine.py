# -*- coding: utf-8 -*-
"""训练图的运行资源。张量、优化器和语料映射只属于本次训练进程。"""
import math
import os
import random
import shutil
import time

import numpy as np
import torch

import device_utils
from llm_models import CharacterChatModel, complete
from model import GPT, CHARS_FILE, META_FILE, has_weights, write_json, read_json
from training_data import TrainingData


def lr_at(config, it):
    """返回第 it 步应该用的学习率。"""
    base = config["lr"]                           # 初始学习率
    warm = int(config["warmup_iters"])            # 预热步数
    total = max(1, int(config["max_iters"]))      # 总步数（至少 1，防止除零）
    if warm > 0 and it < warm:                    # 预热阶段：从 0 线性升到 base
        return base * (it + 1) / warm
    if config["lr_decay"] != "cosine":            # 不衰减就一直是 base
        return base
    min_lr = base * float(config["min_lr_frac"])  # 退火终点
    span = max(1, total - warm)                   # 预热之后还剩多少步
    t = min(1.0, max(0.0, (it - warm) / span))    # 归一化到 [0,1]
    return min_lr + 0.5 * (base - min_lr) * (1.0 + math.cos(math.pi * t))  # 余弦曲线



def _rng_state():
    state = {
        "python": random.getstate(),
        "numpy": np.random.get_state(),
        "torch": torch.get_rng_state(),
    }
    state.update(device_utils.get_rng_state())
    return state


def _restore_rng(path):
    if not os.path.isfile(path):
        return
    state = torch.load(path, map_location="cpu", weights_only=False)
    try:
        random.setstate(state["python"])
        np.random.set_state(state["numpy"])
        torch.set_rng_state(state["torch"])
        if "cuda" in state or "xpu" in state:
            device_utils.set_rng_state(state)
        print("[续训] 已恢复随机数状态")
    except (KeyError, TypeError) as e:
        print(f"[续训] 随机数状态不完整，已跳过：{e}")


def _checkpoints(out_dir):
    """返回 [(step, path)]，按 step 升序。"""
    found = []
    if not os.path.isdir(out_dir):
        return found
    for name in os.listdir(out_dir):
        if not name.startswith("checkpoint-"):
            continue
        p = os.path.join(out_dir, name)
        try:
            step = int(name.split("-", 1)[1])
        except ValueError:
            continue
        if os.path.isdir(p):
            found.append((step, p))
    return sorted(found)


def _checkpoint_kind(path):
    """读取 checkpoint 类型；旧 checkpoint 没有 kind，按 best 处理。"""
    state = read_json(os.path.join(path, "trainer_state.json"), {}) or {}
    kind = str(state.get("kind") or "best")
    return kind if kind in ("best", "forced") else "best"


def prune_checkpoints(out_dir, config):
    """按类型分别保留最近 N 个 checkpoint。

    keep_best_checkpoints / keep_forced_checkpoints：
      -1 = 不限制；0 = 不保留该类；>0 = 保留最近 N 个。
    清理放在新 checkpoint 完整写完之后，避免删到正在写入的目录。
    """
    groups = {"best": [], "forced": []}
    for step, path in _checkpoints(out_dir):
        groups[_checkpoint_kind(path)].append((step, path))

    for kind, limits_key in (("best", "keep_best_checkpoints"),
                             ("forced", "keep_forced_checkpoints")):
        try:
            keep = int(config.get(limits_key, 1))
        except (TypeError, ValueError):
            keep = 1
        if keep < 0:
            continue
        items = groups[kind]
        old = items if keep == 0 else items[:-keep]
        for _step, path in old:
            try:
                shutil.rmtree(path)
                print(f"[存档] 清理旧 {kind} checkpoint：{os.path.basename(path)}")
            except OSError as e:
                print(f"[警告] 无法清理旧 checkpoint {path}：{e}")


class TrainingEngine:
    def __init__(self, config):
        self.config = config
        self.accum = max(1, int(config["grad_accum"]))
        self.tokens_done = 0

    def prepare(self):
        self.data = TrainingData(self.config)

    def initialize(self):
        cfg = self.config
        torch.manual_seed(cfg["seed"])
        np.random.seed(cfg["seed"])
        self.device = device_utils.select_device()
        print(f"[设备] {device_utils.describe(self.device)}")
        self.amp = device_utils.supports_amp(self.device)
        self.model = GPT(len(self.data.chars), cfg["block_size"], cfg["n_layer"],
                         cfg["n_head"], cfg["n_embd"], cfg["dropout"],
                         grad_checkpoint=bool(cfg["grad_checkpoint"])).to(self.device)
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
        print("[训练] 开始")
        os.makedirs(cfg["out_path"], exist_ok=True)

    def _load(self):
        out = self.config["out_path"]
        if self.config["resume"] and os.path.isdir(out):
            checkpoints = _checkpoints(out)
            try:
                if checkpoints:
                    step, path = checkpoints[-1]
                    self.model.load_weights(path)
                    opt_path = os.path.join(path, "optimizer.pt")
                    if os.path.isfile(opt_path):
                        self.opt.load_state_dict(torch.load(opt_path, map_location=self.device, weights_only=False))
                    sched_path = os.path.join(path, "scheduler.pt")
                    if os.path.isfile(sched_path):
                        self.scheduler.load_state_dict(torch.load(sched_path, map_location="cpu", weights_only=False))
                    state = read_json(os.path.join(path, "trainer_state.json"), {}) or {}
                    step = int(state.get("global_step", step))
                    best = float(state.get("best_metric", float("inf")))
                    _restore_rng(os.path.join(path, "rng_state.pth"))
                    print(f"[续训] 从 {path} 的第 {step} 步接着训（最好验证损失 {best:.4f}）")
                    return step, best, True
                if has_weights(out):
                    self.model.load_weights(out)
                    print("[续训] 只有最佳模型、没有 checkpoint；优化器将从零开始")
                    return 0, float("inf"), True
                print("[续训] 没有可用 checkpoint，从头训练")
            except Exception as exc:
                print(f"[续训] 读取失败，改为从头训：{exc}")
                # 不得带着加载了一半的模型或优化器继续。
                self.initialize()
        return 0, float("inf"), False

    def resume(self):
        initial = self._load()
        cfg = self.config
        self.tokens_per_step = cfg["batch_size"] * cfg["block_size"] * self.accum
        print(f"[训练] 每步 {self.tokens_per_step} token"
              f"（batch {cfg['batch_size']} × {cfg['block_size']} 字 × 累积 {self.accum}）")
        if cfg["lr_decay"] == "cosine":
            print(f"[训练] 学习率 {cfg['lr']:.1e} → {cfg['lr']*cfg['min_lr_frac']:.1e}"
                  f"（余弦退火，预热 {cfg['warmup_iters']} 步）")
        self.started = time.monotonic()
        return initial

    def _batch(self, split):
        x, y = self.data.batch(split)
        return torch.from_numpy(x).to(self.device), torch.from_numpy(y).to(self.device)

    @torch.no_grad()
    def evaluate(self):
        self.model.eval()
        out = {}
        try:
            for split in ("train", "val"):
                losses = torch.zeros(self.config["eval_iters"])
                for i in range(self.config["eval_iters"]):
                    with device_utils.autocast(self.device, enabled=self.amp):
                        _, loss = self.model(*self._batch(split))
                    losses[i] = loss.item()
                out[split] = losses.mean().item()
        finally:
            self.model.train()
        out["elapsed"] = time.monotonic() - self.started
        return out

    def report(self, step, metrics, improved):
        elapsed = metrics["elapsed"]
        speed = self.tokens_done / elapsed if elapsed > 0 else 0
        mark = "  ← 已保存" if improved else ""
        lr = self.opt.param_groups[0]["lr"]
        print(f"  step {step:>6} | train {metrics['train']:.4f} | val {metrics['val']:.4f}"
              f" | 困惑度 {math.exp(metrics['val']):>7.1f} | {elapsed:>7.1f}s"
              f" | {speed:>6.0f} tok/s | lr {lr:.1e}{mark}", flush=True)

    def train_block(self, start, stop):
        """按连续区间更新，微批内不调用图引擎。"""
        for _ in range(start, stop):
            self.opt.zero_grad(set_to_none=True)
            for _ in range(self.accum):
                xb, yb = self._batch("train")
                with device_utils.autocast(self.device, enabled=self.amp):
                    _, loss = self.model(xb, yb)
                (loss / self.accum).backward()
            torch.nn.utils.clip_grad_norm_(self.model.parameters(), self.config["grad_clip"])
            self.opt.step()
            self.scheduler.step()
            self.tokens_done += self.tokens_per_step

    def _save_model_dir(self, dest):
        dt = str(self.config.get("save_dtype", "fp32")).lower()
        old_dtype = next(self.model.parameters()).dtype
        if dt in ("fp16", "half"):
            self.model.net.to(torch.float16)
        elif dt in ("bf16", "bfloat16"):
            self.model.net.to(torch.bfloat16)
        try:
            self.model.save_pretrained(dest)
        finally:
            self.model.net.to(old_dtype)
        write_json(os.path.join(dest, CHARS_FILE), self.data.chars)
        write_json(os.path.join(dest, META_FILE), {"config": self.config})

    def save(self, step, best, kind):
        """step 是下次恢复的步号。定时存档只写 checkpoint，最佳模型同时更新根目录。"""
        out = self.config["out_path"]
        ckpt = os.path.join(out, f"checkpoint-{step}")
        os.makedirs(ckpt, exist_ok=True)
        self._save_model_dir(ckpt)
        write_json(os.path.join(ckpt, "trainer_state.json"),
                   {"global_step": step, "best_metric": best, "kind": kind})
        torch.save(self.opt.state_dict(), os.path.join(ckpt, "optimizer.pt"))
        torch.save(self.scheduler.state_dict(), os.path.join(ckpt, "scheduler.pt"))
        torch.save(_rng_state(), os.path.join(ckpt, "rng_state.pth"))
        if kind == "best":
            self._save_model_dir(out)
        prune_checkpoints(out, self.config)
        if kind == "forced":
            print(f"  step {step - 1:>6} | 定时存档", flush=True)

    def _sample(self, prompt):
        stoi = {c: i for i, c in enumerate(self.data.chars)}
        ids = [stoi[c] for c in prompt if c in stoi] or [0]
        idx = torch.tensor([ids], dtype=torch.long, device=self.device)
        out = self.model.generate(idx, max_new_tokens=300, temperature=0.8, top_k=40)
        yield "".join(self.data.chars[i] for i in out[0].tolist())

    def sample(self, best):
        print(f"[训练] 完成，用时 {time.monotonic()-self.started:.1f}s，最好验证损失 {best:.4f}")
        self.model.eval()
        chars = self.data.chars
        prompt = self.config["prompt"] or ("用户：" if all(c in chars for c in "用户：") else chars[0])
        model = CharacterChatModel(model="training-preview", sample=self._sample)
        out = complete(model, [{"role": "user", "content": prompt}])
        print("\n===== 模型生成 =====")
        if self.data.total < 5000:
            print("（注意：语料不到 5000 token，所以下面这些它基本是【原样背出来】的）")
        print()
        print(out.text)
        print("\n====================")
