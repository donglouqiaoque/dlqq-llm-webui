# -*- coding: utf-8 -*-
"""流式读取从零训练的样本。只识别明确的正文、问答字段或真实对话，不猜测任意两个字符串。"""
import json
import os
import zlib

from character_dialog import (TURN_END, USER, answer, clean_text, content_text, question,
                              reasoning_text, system_prompt)

PAIRS = (("input", "target"), ("q", "a"), ("question", "answer"),
         ("src", "tgt"), ("instruction", "output"), ("prompt", "response"),
         ("query", "response"), ("ask", "answer"), ("title", "content"), ("input", "output"))
PLAIN = ("text", "content", "raw_content", "document", "input")
SCALE = 1 << 32
CHUNK_CHARS = 2_000_000
CORPUS_EXTS = (".jsonl", ".ndjson", ".json", ".txt")


def list_corpus_files(path):
    """训练和 WebUI 预检按相同顺序收集文件，预检无需导入 NumPy 或打开语料。"""
    files = []
    for root, dirs, names in os.walk(path):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        files.extend(os.path.join(root, n) for n in names
                     if not n.startswith(".") and n.lower().endswith(CORPUS_EXTS))
    return sorted(files)


def _clean(text):
    return clean_text(text).strip()


def _dialog(messages):
    """一段真实对话的所有回答共用分组键。历史只作条件，不重复监督。"""
    history, records, expected = "", [], "user"
    for message in messages:
        if not isinstance(message, dict):
            return []
        role = message.get("role")
        text = _clean(content_text(message.get("content")))
        if role == "system" and not history:
            history = system_prompt(text)
            continue
        if not text or role != expected:
            return []
        if role == "user":
            history += question(text)
            expected = "assistant"
        else:
            records.append((history, answer(text, reasoning_text(message))))
            history += answer(text)
            expected = "user"
    return records


def parse_row(row, qf="", af=""):
    """返回 [(提示, 目标)]。纯文本的提示为空，回答末尾只有一个专用结束字符。"""
    if not isinstance(row, dict):
        return []
    if not qf:
        if isinstance(row.get("messages"), list):
            return _dialog(row["messages"])
        keys = {k.lower(): k for k in row if isinstance(k, str)}
        for left, right in PAIRS:
            if left in keys and right in keys:
                qf, af = keys[left], keys[right]
                break
    if qf:
        q, a = _clean(row.get(qf)), _clean(row.get(af))
        if not q or not a:
            return []
        if qf.lower() == "instruction" and (extra := _clean(row.get("input"))):
            q += "\n" + extra
        return [(system_prompt(_clean(row.get("system"))) + question(q), answer(a, reasoning_text(row)))]
    for key in PLAIN:
        if text := _clean(row.get(key)):
            return [("", text + "\n")]
    return []


def _records(item, stats):
    with open(item["path"], encoding=item["enc"], errors="replace") as stream:
        if item["fmt"] == "txt":
            # 单个大文件也要能留出验证集。不按字符流尾部切分或把相邻窗口分到两边。
            size = min(32768, max(256, item["size"] // 32))
            while text := stream.read(size):
                yield "", [("", clean_text(text))]
            return
        for number, line in enumerate(stream, 1):
            if not line.strip():
                continue
            if line.lstrip().startswith("["):
                raise ValueError(f"{item['path']} 第 {number} 行是数组，请转换为每行一个对象的 JSONL")
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                stats["bad"] += 1
                continue
            records = parse_row(row, item["qf"], item["af"])
            if not records:
                stats["bad"] += 1
                continue
            yield str(row.get("kind", "")).casefold(), records


def split_key(prompt, text):
    # 按问题划分，不把回答或 kind 混入键；同题不同答案、大小写或空白差异仍在同一侧。
    if USER in prompt:
        prompt = prompt.partition(USER)[2].partition(TURN_END)[0]
    key = "".join(prompt.casefold().split()) if prompt else text.strip()
    return zlib.crc32(key.encode("utf-8", errors="replace"))


def batches(spec, focus, cutoffs, stats):
    """按训练/验证和语料类型分块，保持样本边界。两次扫描使用完全相同的规则。"""
    buckets, sizes = {}, {}
    stats.update(ok=0, bad=0, ranges={})
    for item in spec:
        before = stats["ok"]
        for kind, records in _records(item, stats):
            prompt, text = records[0]
            family = "qa" if prompt else "text"
            key = split_key(prompt, text)
            bounds = stats["ranges"].setdefault(family, [key, key])
            bounds[0] = min(bounds[0], key)
            bounds[1] = max(bounds[1], key)
            split = "val" if key < cutoffs[family] else "train"
            name = (split, "focus" if prompt and kind in focus else family)
            bucket = buckets.setdefault(name, [])
            size = sizes.get(name, 0)
            for prefix, target in records:
                if prefix:
                    bucket.append(prefix)
                bucket.append(target)
                size += len(prefix) + len(target)
            stats["ok"] += len(records)
            if size >= CHUNK_CHARS:
                yield name, bucket
                buckets[name] = []
                size = 0
            sizes[name] = size
        if stats["ok"] == before:
            raise ValueError(f"{item['path']} 没有有效样本，请检查编码和问答字段")
    for name, bucket in buckets.items():
        if bucket:
            yield name, bucket
