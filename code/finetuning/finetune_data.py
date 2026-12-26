# -*- coding: utf-8 -*-
r"""本地监督微调样本。保留底座的词表，不用原始训练页的切词缓存。"""
import json
from pathlib import Path

from local_model import character_dialog as dialog

IGNORE = -100
PAIRS = (("instruction", "output"), ("input", "target"), ("prompt", "response"),
         ("question", "answer"), ("query", "response"), ("q", "a"),
         ("src", "tgt"), ("ask", "answer"), ("title", "content"), ("input", "output"))


class CharTokenizer:
    """项目 GPT-2 使用固定字符表。和训练页一样跳过表外字符，不扩展嵌入矩阵。"""
    chat_template = None
    pad_token_id = 0

    def __init__(self, folder: Path):
        self.chars = json.loads((folder / "chars.json").read_text(encoding="utf-8"))
        if not isinstance(self.chars, list) or not self.chars or not all(
                isinstance(c, str) and len(c) == 1 for c in self.chars):
            raise ValueError("chars.json 需要非空字符数组")
        self.vocab = {c: i for i, c in enumerate(self.chars)}
        self.eos_token_id = self.vocab.get(dialog.TURN_END)

    def encode(self, text, add_special_tokens=False):
        return [self.vocab[c] for c in text if c in self.vocab]

    def save_pretrained(self, folder):
        (Path(folder) / "chars.json").write_text(
            json.dumps(self.chars, ensure_ascii=False), encoding="utf-8")


def _records(path: Path):
    with path.open(encoding="utf-8-sig") as f:
        if path.suffix.lower() == ".json":
            data = json.load(f)
            yield from enumerate(data if isinstance(data, list) else [data], 1)
            return
        for number, line in enumerate(f, 1):
            if line.strip():
                try:
                    yield number, json.loads(line)
                except json.JSONDecodeError as exc:
                    raise ValueError(f"{path.name} 第 {number} 行不是合法 JSON") from exc


def _reply(message, content):
    reply = {"role": "assistant", "content": content}
    if reasoning := dialog.reasoning_text(message):
        reply["reasoning_content"] = reasoning
    return reply


def _messages(row: dict) -> list[dict]:
    if "messages" in row:
        messages = row["messages"]
        if (not isinstance(messages, list) or not messages or
                any(not isinstance(m, dict) or m.get("role") not in ("user", "assistant", "system")
                    or not isinstance(m.get("content"), str) for m in messages)
                or not any(i and m["role"] == "assistant" and m["content"].strip()
                           for i, m in enumerate(messages))):
            raise ValueError("messages 需包含文本对话和有效的 assistant 回答")
        return [_reply(m, m["content"]) if m["role"] == "assistant"
                else {"role": m["role"], "content": m["content"]} for m in messages]
    fields = {str(k).lower(): v for k, v in row.items()}
    for q, a in PAIRS:
        if q in fields and a in fields:
            prompt, answer = fields[q], fields[a]
            if not all(isinstance(v, str) and v.strip() for v in (prompt, answer)):
                raise ValueError(f"{q} 和 {a} 应为非空文本")
            if q == "instruction" and fields.get("input"):
                prompt += "\n" + str(fields["input"])
            system = dialog.clean_text(fields.get("system")).strip()
            messages = [{"role": "system", "content": system}] if system else []
            return messages + [{"role": "user", "content": prompt}, _reply(row, answer)]
    raise ValueError("需要 text、messages 或问答字段（如 input/target、instruction/output）")


def _exchange(tokenizer, history, answer):
    # 历史只用上轮正文，本轮的独立标注才用于监督。
    history = [{"role": m["role"], "content": m["content"]} for m in history]
    if isinstance(tokenizer, CharTokenizer):
        if not dialog.has_template(tokenizer.vocab):
            raise ValueError("字符底座缺少结构化对话标记。请用新格式从零训练对话模型，或使用纯文本微调")
        if not history or history[-1]["role"] != "user":
            raise ValueError("字符模型的每个 assistant 回答前都应有 user 问题")
        prefix, _ = dialog.build_prompt(history, tokenizer.vocab, None, True)
        content = dialog.vocab_text(answer["content"], tokenizer.vocab).strip()
        reasoning = dialog.vocab_text(dialog.reasoning_text(answer), tokenizer.vocab).strip()
        if not prefix or not content:
            raise ValueError("本轮问题或回答没有可用字符，请检查语料和底座词表")
        return tokenizer.encode(prefix), tokenizer.encode(dialog.answer(content, reasoning))
    if tokenizer.chat_template:
        prefix = tokenizer.apply_chat_template(history, tokenize=False, add_generation_prompt=True)
        whole = tokenizer.apply_chat_template(history + [answer], tokenize=False,
                                              add_generation_prompt=False)
        # 某些模板在生成提示中插入额外的思考标记。绝不把提示部分计入回答损失。
        suffix = whole[len(prefix):] if whole.startswith(prefix) else answer["content"]
    else:
        # 外部底座没有聊天模板时使用可见角色名，不向其词表添加项目控制 ID。
        prefix = "".join(f"<|{m['role']}|>\n{m['content']}\n" for m in history) + "<|assistant|>\n"
        suffix = answer["content"] + "\n"
        if reasoning := dialog.reasoning_text(answer):
            suffix = f"<|reasoning|>\n{reasoning}\n<|final|>\n" + suffix
    prompt = tokenizer.encode(prefix, add_special_tokens=False)
    target = tokenizer.encode(suffix, add_special_tokens=False)
    eos = tokenizer.eos_token_id
    if not prompt or not target or not tokenizer.encode(answer["content"], add_special_tokens=False):
        raise ValueError("提示或回答没有可用 token，请检查语料和底座词表")
    if eos is not None and eos not in target[-2:]:
        target.append(eos)
    return prompt, target


def _windows(prompt, target, limit, user_id=None):
    """长回答分块，保留左侧上下文，保证每块移位后有监督目标。"""
    history = prompt[-(limit - 1):]
    cursor = 0
    while cursor < len(target):
        # 一次放不下时为问题和上文保留最多半个窗口，剩余回答逐段监督且不重复计分。
        remaining = len(target) - cursor
        take = min(remaining, limit - min(len(history), limit // 2))
        budget = limit - take
        if user_id is not None and not cursor and len(prompt) > budget:
            if budget < 4:
                raise ValueError("字符对话需要至少 4 个提示位置，请增大 max_length 至 8 或以上")
            starts = [i for i, token in enumerate(prompt) if token == user_id]
            context = [t for s in dialog.prompt_ranges(starts, len(prompt), budget) for t in prompt[s]]
        else:
            context = history[-budget:]
        tokens = target[cursor:cursor + take]
        yield context + tokens, [IGNORE] * len(context) + tokens
        history = (context + tokens)[-(limit - 1):]
        cursor += take


def _plain(tokenizer, chunks, limit):
    ids = []
    for text in chunks:
        if isinstance(tokenizer, CharTokenizer):
            text = dialog.clean_text(text)
        ids.extend(tokenizer.encode(text, add_special_tokens=False))
        pos = 0
        # 下一块保留上一个 token，避免丢掉跨窗口的预测目标。
        while len(ids) - pos >= limit:
            seq = ids[pos:pos + limit]
            yield seq, seq.copy()
            pos += limit - 1
        ids = ids[pos:]
    if ids and tokenizer.eos_token_id is not None and ids[-1] != tokenizer.eos_token_id:
        ids.append(tokenizer.eos_token_id)
    if len(ids) >= 2:
        yield ids, ids.copy()


def samples(files, tokenizer, limit):
    user_id = tokenizer.vocab.get(dialog.USER) if isinstance(tokenizer, CharTokenizer) else None
    for path in files:
        if path.suffix.lower() == ".txt":
            with path.open(encoding="utf-8-sig") as f:
                yield from _plain(tokenizer, iter(lambda: f.read(65536), ""), limit)
            continue
        for number, row in _records(path):
            try:
                if not isinstance(row, dict):
                    raise ValueError("每条语料应为一个 JSON 对象")
                if isinstance(row.get("text"), str) and "messages" not in row:
                    yield from _plain(tokenizer, [row["text"]], limit)
                    continue
                messages = _messages(row)
                for i, m in enumerate(messages):
                    if i and m["role"] == "assistant" and m["content"].strip():
                        prompt, target = _exchange(tokenizer, messages[:i], m)
                        yield from _windows(prompt, target, limit, user_id)
            except ValueError as exc:
                raise ValueError(f"{path.name} 第 {number} 条：{exc}") from exc


def collate(batch, pad_id: int) -> dict:
    width = max(len(ids) for ids, _ in batch)
    inputs, masks, labels = [], [], []
    for ids, target in batch:
        n = width - len(ids)
        inputs.append(ids + [pad_id] * n)
        masks.append([1] * len(ids) + [0] * n)
        labels.append(target + [IGNORE] * n)
    return {"input_ids": inputs, "attention_mask": masks, "labels": labels}
