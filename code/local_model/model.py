# -*- coding: utf-8 -*-
r"""模型定义（transformers 版）
=================================================================
训练（code\training\train.py）、对话（code\chat\chat.py）、桥接服务（code\bridge\http_server.py）
都从这里 import，**不要再各自复制一份**。

实现从手写 GPT 换成了 HuggingFace transformers 的 GPT2LMHeadModel：
    · 仍然是 Decoder-only、字符级、从零训练；
    · 仍然用项目自己的 chars / stoi / itos，不引入 HuggingFace tokenizer；
    · 保存为 HuggingFace 标准目录：
          model/<名字>/config.json
          model/<名字>/model.safetensors（或 pytorch_model.bin）
          model/<名字>/chars.json
          model/<名字>/meta.json
      续训使用 Trainer 风格目录：
          model/<名字>/checkpoint-<step>/
              config.json / model.safetensors
              optimizer.pt / scheduler.pt / trainer_state.json / rng_state.pth
      旧版自定义 .pt 不能直接加载，需要重新训练。

接口：
    GPT(vocab, block_size, n_layer, n_head, n_embd, dropout, ...)
    forward(idx)             -> 全部位置的 logits
    forward(idx, targets)    -> 有监督位置的 (logits, loss)
    sample(idx, n, ...)      -> 逐 token 产出 id（流式）
"""
import copy
import json
import os

import torch
import torch.nn as nn
import torch.nn.functional as F
from transformers import GPT2Config, GPT2LMHeadModel

# HuggingFace 标准目录里的文件名；chars / meta 是本项目额外元数据
CHARS_FILE = "chars.json"
META_FILE = "meta.json"
WEIGHT_FILES = ("model.safetensors", "pytorch_model.bin")


def has_weights(path):
    """目录是否是本项目可加载的 HF 标准权重目录。"""
    return (os.path.isdir(path)
            and os.path.isfile(os.path.join(path, "config.json"))
            and any(os.path.isfile(os.path.join(path, w)) for w in WEIGHT_FILES))


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json(path, obj):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.write("\n")


class GPT(nn.Module):
    """对 GPT2LMHeadModel 的薄封装：保持旧版调用接口，内部全部交给 transformers。"""

    def __init__(self, vocab, block_size, n_layer, n_head, n_embd, dropout,
                 grad_checkpoint=False, end_token_id=None):
        super().__init__()
        self.block_size = block_size
        self.grad_checkpoint = grad_checkpoint
        cfg = GPT2Config(
            vocab_size=vocab,
            n_positions=block_size,
            n_ctx=block_size,
            n_embd=n_embd,
            n_layer=n_layer,
            n_head=n_head,
            n_inner=4 * n_embd,
            activation_function="gelu_new",
            resid_pdrop=dropout,
            embd_pdrop=dropout,
            attn_pdrop=dropout,
            tie_word_embeddings=True,
            # id 0 是高频正文字符，不能兼任起止标志或填充标志。
            bos_token_id=None,
            eos_token_id=end_token_id,
            pad_token_id=None,
            use_cache=False,
        )
        self.net = GPT2LMHeadModel(cfg)
        if grad_checkpoint:
            self.net.gradient_checkpointing_enable()

    @classmethod
    def from_pretrained(cls, load_dir):
        """加载本项目自己训练出的 HF 标准目录（不是第三方预训练权重）。"""
        obj = cls.__new__(cls)
        nn.Module.__init__(obj)
        obj.net = GPT2LMHeadModel.from_pretrained(
            load_dir, local_files_only=True, trust_remote_code=False, weights_only=True)
        obj.block_size = int(obj.net.config.n_positions)
        obj.grad_checkpoint = False
        return obj

    def save_pretrained(self, save_dir, dtype=None):
        """只有推理副本可降精度，保留共享词嵌入，不转换正在训练的参数。"""
        net = self.net
        if dtype is not None and dtype != next(net.parameters()).dtype:
            # 用参数映射保留输入/输出的权重共享，避免在显存里再复制整份网络。
            params = {id(p): nn.Parameter(p.detach().to(device="cpu", dtype=dtype), requires_grad=False)
                      for p in net.parameters()}
            net = copy.deepcopy(net, params)
        net.save_pretrained(save_dir, safe_serialization=True)

    def load_weights(self, load_dir):
        """仅用于已核对训练身份和语料的完整 checkpoint。严格加载到当前结构。"""
        from safetensors.torch import load_model
        load_model(self.net, os.path.join(load_dir, "model.safetensors"), strict=True)

    def _hidden(self, idx):
        # 全部有效位置都在右填充之前，因果注意力看不到右侧填充。旧目录可能将 0 设为 pad。
        mask = torch.ones_like(idx) if self.net.config.pad_token_id is not None else None
        return self.net.transformer(input_ids=idx, attention_mask=mask,
                                    use_cache=False, return_dict=True).last_hidden_state

    def forward(self, idx, targets=None):
        hidden = self._hidden(idx)
        if targets is None:
            return self.net.lm_head(hidden)
        # y 已经左移一位。提示和右侧填充不计损失，也不为它们分配整张词表的 logits。
        valid = targets.ne(-100)
        logits = self.net.lm_head(hidden[valid])
        return logits, F.cross_entropy(logits, targets[valid])

    @torch.no_grad()
    def sample(self, idx, n, temperature=1.0, top_k=None, repeat_penalty=1.0):
        """按滑动窗口逐字采样。只惩罚本次生成的重复字符，不惩罚问题中的字。"""
        start = idx.size(1)
        for _ in range(n):
            hidden = self._hidden(idx[:, -self.block_size:])
            logits = self.net.lm_head(hidden[:, -1, :]).float()
            if repeat_penalty > 1 and idx.size(1) > start:
                recent = idx[:, max(start, idx.size(1) - 64):]
                scores = logits.gather(1, recent)
                scores = torch.where(scores < 0, scores * repeat_penalty, scores / repeat_penalty)
                logits.scatter_(1, recent, scores)
            if temperature <= 0:
                nxt = logits.argmax(dim=-1, keepdim=True)
            else:
                logits = logits / float(temperature)
                if top_k and top_k > 0:
                    v, _ = torch.topk(logits, min(int(top_k), logits.size(-1)))
                    logits[logits < v[:, [-1]]] = -float("inf")
                nxt = torch.multinomial(F.softmax(logits, dim=-1), 1)
            idx = torch.cat([idx, nxt], dim=1)
            yield int(nxt.item())
