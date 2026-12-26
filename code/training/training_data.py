# -*- coding: utf-8 -*-
"""流式扫描语料、生成字符词表缓存并按批次访问内存映射。"""
import hashlib
import json
import os
import sys
import time

import numpy as np

from core import cache_layout, common
from local_model.character_dialog import (
    CHAT_FORMAT, FINAL, REASONING, SPECIAL, TURN_END, USER,
    has_template, prompt_ranges, trim_filtered_part,
)
from training.training_records import SCALE, batches, list_corpus_files


def detect_encoding(path):
    """自动识别编码 —— Windows 记事本存出来的 txt 通常是 GBK，不是 UTF-8"""
    # utf-8-sig 也支持无 BOM 的 UTF-8，避免文件首行带 BOM 时丢失。
    for enc in ("utf-8-sig", "utf-8", "gb18030", "big5"):
        try:
            with open(path, encoding=enc) as f:
                f.read(2_000_000)       # 只读前 2M 字符，足够判断常见编码
            return enc                  # 能完整解码就认为命中
        except UnicodeDecodeError:
            continue                    # 解不开就换下一种
    return None                         # 都失败，调用方会跳过这个文件


def detect_format(path, config):
    """auto 模式：看扩展名，再看文件开头是不是 { 或 ["""
    if config["data_format"] in ("txt", "jsonl"):
        return config["data_format"]    # 配置显式指定，直接听配置
    if path.lower().endswith((".jsonl", ".ndjson", ".json")):
        return "jsonl"                  # 扩展名已经说明是 JSON 系列
    with open(path, "rb") as f:
        head = f.read(4096)             # 只读开头 4 KB，用来猜格式
    if head.startswith(b"\xef\xbb\xbf"):        # 去掉 UTF-8 BOM 再判断
        head = head[3:]
    return "jsonl" if head.lstrip()[:1] in (b"{", b"[") else "txt"


def resolve_corpus_files(config):
    """确定语料文件：data_path 必须是一个目录；没有配置就直接报错。"""
    p = config["data_path"]                         # 配置里的语料目录
    if p:
        if os.path.isfile(p):                       # 只接受目录，避免用户把单个文件填进来
            print(f"[数据] x data_path 是文件，现在只接受文件夹：{p}")
            print(f"[数据]   建一个目录把它放进去，然后把 data_path 指向目录，例如：")
            name = os.path.splitext(os.path.basename(p))[0]
            print(f"[数据]     mkdir res\\{name}  &&  move \"{p}\" res\\{name}\\")
            print(f"[数据]     data_path=res/{name}")
            sys.exit(1)
        files = list_corpus_files(p)                # 扫描目录下的所有语料文件
        if files:
            return files                            # 有文件就正常返回
        if os.path.isdir(p):
            print(f"[数据] x 目录里没有 .txt / .jsonl / .ndjson / .json：{p}")
        else:
            print(f"[数据] x 找不到目录：{p}")
        print(f"[数据]   当前工作目录：{os.getcwd()}")
        print('[数据]   路径带反斜杠的话，用引号包起来试试，例如 data_path="res/my corpus"')
        print("=" * 62)
        print("  没有语料，训练无法开始。")
        print("=" * 62)
        sys.exit(1)

    print("=" * 62)
    print("[数据] x 没有配置 data_path")
    print('       请在 properties\\train\\<配置>.properties 里写 data_path=res\\<语料目录>')
    print("=" * 62)
    sys.exit(1)


def inspect_corpus(files, config):
    """给每个文件定好编码 / 格式 / 问答字段，并记下大小和修改时间（缓存指纹要用）"""
    spec = []                                       # 每个文件的“读取说明书”
    for path in files:
        enc = detect_encoding(path)                 # 先猜编码
        if enc is None:
            print(f"[数据] ! 跳过（编码认不出）：{path}")
            continue                                # 猜不出编码的文件直接跳过
        fmt = detect_format(path, config)                   # 判断 txt / jsonl
        qf, af = config["q_field"], config["a_field"]  # 留空时按行识别，允许混合格式
        spec.append(dict(path=path, enc=enc, fmt=fmt, qf=qf, af=af,
                         size=os.path.getsize(path), mtime=os.stat(path).st_mtime_ns))
    if not spec:
        print("[数据] x 没有可用的语料文件")
        sys.exit(1)
    return spec                                     # 交给后面的统计/编码流程


def _char_counts(spec, focus, cutoffs):
    """只从训练分组统计字频。小样本恰好全落在一侧时，按实际哈希范围修正一次。"""
    for attempt in range(2):
        counts = np.zeros(0x110000, dtype=np.int64)
        stats, seen = {}, 0
        for (split, _), parts in batches(spec, focus, cutoffs, stats):
            if split == "train":
                cp = np.frombuffer("".join(parts).encode("utf-32-le", "replace"), dtype="<u4")
                counts += np.bincount(cp, minlength=len(counts))
            seen += sum(map(len, parts))
            print(f"\r[词表] 已扫描 {seen:,} 字符", end="", flush=True)
        print()
        adjusted = dict(cutoffs)
        for family, (lo, hi) in stats["ranges"].items():
            adjusted[family] = min(hi, max(lo + 1, cutoffs[family])) if lo != hi else 0
        if adjusted == cutoffs:
            return counts
        cutoffs.update(adjusted)
    raise ValueError("语料在统计期间变化，无法得到稳定的训练和验证分组")


def build_vocab(counts, max_vocab):
    """仅从训练集选取高频正文。存在问答时独立保留完整的结构标记。"""
    max_vocab = max_vocab or 65536
    keep = np.flatnonzero(counts)
    keep = keep[(keep >= 32) | (keep == 10) | (keep == 9)]
    ordered = keep[np.argsort(-counts[keep], kind="stable")]
    reserved = list(SPECIAL.values()) if counts[ord(TURN_END)] else []
    if not len(reserved) < max_vocab <= 65536:
        raise ValueError("max_vocab 应能容纳对话标记和正文，且不得超过 65,536")
    chars = [chr(int(i)) for i in ordered[:max_vocab - len(reserved)]] + reserved
    if len(chars) <= len(reserved):
        raise ValueError("训练分组没有足够的有效字符")
    return chars


def _encode(parts, table, offset, qa):
    """返回编码和 (首位置, 提示长度, 目标长度) 索引。偏移一律使用 64 位。"""
    cp = np.frombuffer("".join(parts).encode("utf-32-le", "replace"), dtype="<u4")
    tokens = table[cp]
    valid = tokens >= 0
    if not qa:
        ids = tokens[valid].astype("<u2")
        index = np.array([[offset, 0, len(ids)]], dtype="<u8")
        return ids, index, len(cp) - len(ids)
    if any(table[ord(c)] < 0 for c in SPECIAL.values()):
        raise ValueError("问答词表缺少结构标记，请用当前语料重新建表")
    omitted = len(cp) - int(valid.sum())
    lengths = np.fromiter(map(len, parts), dtype=np.int64, count=len(parts))
    if omitted:
        # 不改变按原问题确定的分组。只重新整理发生丢字的字段，保留正文内部的空格和换行。
        affected = ~np.logical_and.reduceat(valid, lengths.cumsum() - lengths)
        missing = dict.fromkeys(np.unique(cp[~valid]).tolist())
        parts = list(parts)
        for i in np.flatnonzero(affected):
            parts[i] = trim_filtered_part(parts[i].translate(missing))
            lengths[i] = len(parts[i])
        cp = np.frombuffer("".join(parts).encode("utf-32-le", "replace"), dtype="<u4")
        tokens = table[cp]
        if np.any(tokens < 0):
            raise ValueError("问答清理后仍有无效的字符编号，请检查语料编码")
    ids = tokens.astype("<u2")
    sizes = lengths.reshape(-1, 2)
    spans = sizes.sum(axis=1)
    ends = spans.cumsum()
    starts = offset + ends - spans
    # 只查本轮：空问题以 user/end/assistant 收尾，空回答以 final/end 收尾。
    # 系统提示、历史或思考仍有字符时也不能把这种样本当作有效问答。
    good = ((ids[ends - sizes[:, 1] - 3] != table[ord(USER)]) &
            (ids[ends - 2] != table[ord(FINAL)]))
    index = np.column_stack((starts, sizes))[good].astype("<u8")
    return ids, index, omitted


def _write_cache(stream, spec, chars, focus, cutoffs):
    """文件前部存连续 uint16 token，尾部是按用途分组的短索引。缓存管理仍只需处理两个文件。"""
    table = np.full(0x110000, -1, dtype=np.int32)
    table[list(map(ord, chars))] = np.arange(len(chars))
    indexes, stats = {}, {}
    total = dropped = empty_answers = 0
    annotated = {"train": 0, "val": 0}
    for (split, family), parts in batches(spec, focus, cutoffs, stats):
        ids, index, omitted = _encode(parts, table, total, family != "text")
        stream.write(ids)
        if family != "text":
            empty_answers += len(parts) // 2 - len(index)
            targets = index[:, 0] - total + index[:, 1]
            annotated[split] += int(np.count_nonzero(ids[targets] == table[ord(REASONING)]))
        if len(index) and len(ids) > 1:
            indexes.setdefault(split + "/" + family, []).append(index)
        total += len(ids)
        dropped += omitted
        print(f"\r[编码] 已写出 {total:,} token", end="", flush=True)
    print()
    groups = {}
    for name, chunks in sorted(indexes.items()):
        rows = sum(map(len, chunks))
        targets = sum(int(idx[:, 2].sum()) for idx in chunks)
        groups[name] = {"offset": stream.tell(), "rows": rows,
                        "targets": targets - rows if name.endswith("/text") else targets}
        for chunk in chunks:
            stream.write(chunk)
    if total < 1000:
        raise ValueError(f"编码后只有 {total} 个 token，至少需要 1,000 个")
    if "qa" in stats["ranges"]:
        for split in ("train", "val"):
            if not any(f"{split}/{name}" in groups for name in ("qa", "focus")):
                raise ValueError("问答需要独立的训练和验证样本，请检查词表或增加不同问题")
    elif "train/text" not in groups or "val/text" not in groups:
        raise ValueError("正文需要独立的训练和验证样本，请提供更多不同的内容")
    print(f"[数据] 解析 {stats['ok']:,} 条，跳过 {stats['bad']:,} 条无效记录")
    return dict(chars=chars, total=total, dropped=dropped, empty_answers=empty_answers, groups=groups,
                annotated=annotated, built=time.strftime("%Y-%m-%d %H:%M:%S"))


def _cache_matches(meta, want, size):
    if not isinstance(meta, dict) or not all(meta.get(k) == v for k, v in want.items()):
        return False
    if type(meta.get("total")) is not int or meta["total"] < 1000:
        return False
    if not meta.get("chars") or not meta.get("groups"):
        return False
    if any(not name.endswith("/text") for name in meta["groups"]):
        if not has_template(set(meta["chars"])):
            return False
        if not all(type(meta.get("annotated", {}).get(s)) is int for s in ("train", "val")):
            return False
    offset = meta["total"] * 2
    for name, group in sorted(meta["groups"].items()):
        if name not in {s + "/" + k for s in ("train", "val") for k in ("text", "qa", "focus")}:
            return False
        if group["offset"] != offset or group["rows"] <= 0 or group["targets"] <= 0:
            return False
        offset += group["rows"] * 24
    return offset == size


def prepare_data(config):
    files = resolve_corpus_files(config)
    spec = inspect_corpus(files, config)
    root = os.path.abspath(config["data_path"])
    focus = sorted({k.strip().casefold() for k in config["qa_focus_kinds"].split(",") if k.strip()})
    want = dict(layout=3, dialog_format=CHAT_FORMAT, focus=focus,
                files=[[os.path.relpath(x["path"], root), x["size"], x["mtime"], x["fmt"],
                        x["enc"], x["qf"], x["af"]] for x in spec],
                max_vocab=config["max_vocab"], val_frac=config["val_frac"])
    tag = hashlib.sha256(json.dumps(want, sort_keys=True).encode("utf-8")).hexdigest()[:10]
    bin_path, meta_path = cache_layout.training_paths(config["cache_dir"], tag)
    common.hide_dir(config["cache_dir"])
    try:
        with open(meta_path, encoding="utf-8") as f:
            meta = json.load(f)
        if _cache_matches(meta, want, os.path.getsize(bin_path)):
            try:
                os.utime(meta_path, None)
            except OSError:
                pass
            print(f"[数据] 复用缓存 {bin_path}")
            return meta, bin_path, tag
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        pass
    print(f"[数据] {len(files)} 个文件，共 {sum(x['size'] for x in spec)/1e6:.1f} MB")
    cutoffs = dict.fromkeys(("text", "qa"), int(SCALE * config["val_frac"]))
    counts = _char_counts(spec, focus, cutoffs)
    chars = build_vocab(counts, config["max_vocab"])
    print(f"[词表] 从训练集保留 {len(chars)} 个字符")
    with open(bin_path, "wb") as stream:
        meta = {**want, **_write_cache(stream, spec, chars, focus, cutoffs)}
    if any(os.stat(x["path"]).st_mtime_ns != x["mtime"] for x in spec):
        raise ValueError("语料在编码期间发生变化，请检查文件后重新开始")
    cache_layout.atomic_json(meta_path, meta, root=config["cache_dir"])
    return meta, bin_path, tag


IGNORE = -100


def qa_fraction(config, step):
    """用前一段学习通用语言；余下时间一半线性提高问答比例，一半保持目标比例。"""
    start, end = config["qa_ratio_start"], config["qa_ratio_end"]
    begin = config["qa_ramp_start"]
    progress = step / max(config["max_iters"] - 1, 1)
    mix = min(1.0, max(0.0, 2 * (progress - begin) / (1 - begin)))
    return start + (end - start) * mix


class WindowPool:
    """紧凑的样本索引。正文连续预测，问答独立分窗，长回答的每个字只作为目标一次。"""
    def __init__(self, tokens, spans, block, seed, family, batch_size=1, user_id=None):
        self.user_id = user_id
        self.tokens, self.spans, self.block = tokens, spans, block
        self.seed, self.family = seed, family
        self.position = 0
        self.order = None
        self.epoch = -1
        if family == "text":
            # 下个窗口的第一个输入是上一个窗口的最后一个目标。
            n = (spans[:, 2] - 1 + block - 1) // block
        else:
            half = block // 2
            fits = spans[:, 1] + spans[:, 2] <= block + 1
            n = np.where(fits, 1, (spans[:, 2] + half - 1) // half)
        self.ends = np.cumsum(n, dtype=np.int64)
        self.size = int(self.ends[-1])
        self.batch_size = batch_size
        self.widths = None
        if family != "text" and batch_size > 1 and self.size >= 8 * batch_size:
            # 长回答首窗按半个窗口取目标，后续窗口总能从左侧补足上下文。
            first = np.where(fits, spans[:, 2], np.minimum(spans[:, 2], half))
            self.widths = np.full(self.size, block, dtype=np.int32)
            self.widths[self.ends - n.astype(np.int64)] = np.minimum(block, spans[:, 1] + first - 1)

    def _shuffle(self, epoch):
        rng = np.random.default_rng([self.seed, epoch, ("text", "qa", "focus").index(self.family)])
        order = np.arange(self.size, dtype=np.uint32 if self.size < 2**32 else np.int64)
        rng.shuffle(order)
        if self.widths is not None:
            # 仅在随机抽出的 8 批内按长度分组，再打乱批次顺序，避免全局从短到长。
            # 跨过轮次边界的半批沿用随机顺序，后续批次仍对齐。
            batch = self.batch_size
            start = (-epoch * self.size) % batch
            size = (self.size - start) // (8 * batch) * (8 * batch)
            groups = order[start:start + size].reshape(-1, 8 * batch)
            indices = np.argsort(self.widths[groups], axis=1, kind="stable")
            groups[:] = np.take_along_axis(groups, indices, axis=1)
            rng.shuffle(groups.reshape(-1, batch), axis=0)
        self.epoch, self.order = epoch, order

    def draw(self, count):
        """每轮洗牌不放回。只需保存已取窗口数，即可从相同的排列继续。"""
        while count:
            epoch, pos = divmod(self.position, self.size)
            if epoch != self.epoch:
                self._shuffle(epoch)
            n = min(count, self.size - pos)
            self.position += n
            count -= n
            yield from self.order[pos:pos + n]

    def window(self, number):
        row = int(np.searchsorted(self.ends, number, side="right"))
        part = int(number) - (int(self.ends[row - 1]) if row else 0)
        start, prompt, length = map(int, self.spans[row])
        block = self.block
        if not prompt:
            pos = start + part * block
            seq = self.tokens[pos:min(start + length, pos + block + 1)]
            return seq, 0
        if prompt + length <= block + 1:
            return self.tokens[start:start + prompt + length], prompt - 1
        # 首窗按完整轮次裁剪，长回答后续分段以前文为条件。
        cursor = part * (block // 2)
        size = min(length - cursor, block // 2)
        context = block + 1 - size
        pos = start + prompt + cursor
        if not cursor and prompt > context:
            prefix = self.tokens[start:pos]
            starts = np.flatnonzero(prefix == self.user_id) if self.user_id is not None else [0]
            ranges = prompt_ranges(starts, prompt, context)
            seq = np.concatenate([*(prefix[s] for s in ranges), self.tokens[pos:pos + size]])
        else:
            seq = self.tokens[max(start, pos - context):pos + size]
        return seq, len(seq) - size - 1

    def batch(self, numbers):
        return self.padded([self.window(i) for i in numbers])

    @staticmethod
    def padded(rows):
        width = max(len(seq) for seq, _ in rows) - 1
        x = np.zeros((len(rows), width), dtype=np.int64)
        y = np.full_like(x, IGNORE)
        for i, (seq, hidden) in enumerate(rows):
            n = len(seq) - 1
            x[i, :n] = seq[:-1]
            y[i, hidden:n] = seq[hidden + 1:]
        return x, y


class TrainingData:
    """训练和验证共享只读映射，各自使用独立采样器。"""
    def __init__(self, config):
        meta, path, self.tag = prepare_data(config)
        self.config = config
        self.chars, self.total = meta["chars"], meta["total"]
        self.batch_size = config["batch_size"]
        tokens = np.memmap(path, dtype="<u2", mode="r", shape=(self.total,))
        self.pools = {"train": {}, "val": {}}
        print(f"[数据] 词表 {len(self.chars)} | 总量 {self.total:,} token | "
              f"词表外丢弃 {meta['dropped']:,} 字 | 缓存 {self.tag}")
        if has_template(set(self.chars)):
            print(f"[数据] {CHAT_FORMAT} | 含独立思考标注的问答 · 训练 {meta['annotated']['train']:,} 条"
                  f" · 验证 {meta['annotated']['val']:,} 条")
        if meta["empty_answers"]:
            print(f"[数据] 词表过滤后问题或回答为空，跳过 {meta['empty_answers']:,} 条问答")
        for name, group in sorted(meta["groups"].items()):
            split, family = name.split("/")
            spans = np.memmap(path, dtype="<u8", mode="r", offset=group["offset"], shape=(group["rows"], 3))
            pool = WindowPool(tokens, spans, config["block_size"], config["seed"], family,
                              self.batch_size if split == "train" else 1,
                              user_id=self.chars.index(USER) if family != "text" else None)
            self.pools[split][family] = pool
            print(f"[数据] {name} · {pool.size:,} 个窗口 · {group['targets']:,} 个目标字符")
        if config["qa_focus_kinds"] and "focus" not in self.pools["train"]:
            print("[警告] 未匹配到优先问答类型，按现有分组采样。")
        if config["chat_mode"] and not self.answer_weights("train"):
            print("[警告] 语料没有问答，训练只能学习正文续写。")
        if self.total < 100_000:
            print("[提示] 语料不足 10 万字符，模型容易背诵，样例不代表泛化能力。")

    def positions(self):
        return {name: pool.position for name, pool in self.pools["train"].items()}

    def restore(self, positions):
        if not isinstance(positions, dict) or positions.keys() != self.pools["train"].keys() or not all(
                type(v) is int and v >= 0 for v in positions.values()):
            raise ValueError("训练存档的采样进度与当前语料分组不匹配")
        for name, pos in positions.items():
            self.pools["train"][name].position = pos

    def answer_weights(self, split):
        groups = self.pools[split]
        if "focus" in groups and "qa" in groups:
            weight = self.config["qa_focus_ratio"]
            return {"focus": weight, "qa": 1 - weight}
        return {name: 1.0 for name in ("focus", "qa") if name in groups}

    def batch(self, step, micro):
        pools = self.pools["train"]
        rng = np.random.default_rng([self.config["seed"], step, micro, 77])
        weights = self.answer_weights("train")
        family = "text"
        if weights and ("text" not in pools or rng.random() < qa_fraction(self.config, step)):
            family = "focus" if rng.random() < weights.get("focus", 0) else "qa"
        pool = pools[family]
        return family, pool.batch(pool.draw(self.batch_size))

    def evaluation(self, split, family, fraction):
        """固定留出窗口，不动训练游标和随机数。小验证集用所有样本，不重复抽取。"""
        pool = self.pools[split][family]
        limit = max(1, round(self.batch_size * self.config["eval_iters"] * fraction))
        rng = np.random.default_rng([self.config["seed"], int(split == "val"), 99])
        numbers = rng.choice(pool.size, size=min(pool.size, limit), replace=False)
        for i in range(0, len(numbers), self.batch_size):
            yield pool.batch(numbers[i:i + self.batch_size])

    def question_probe(self):
        """仅在留出集对照原问题和错配问题。相邻长度配对，保持两边答案、位置和掩码完全相同。"""
        groups = self.pools["val"]
        pool = groups.get("focus") or groups.get("qa")
        if pool is None or len(pool.spans) < 2:
            return
        rng = np.random.default_rng([self.config["seed"], 133])
        limit = min(len(pool.spans), 64)
        spans = pool.spans[rng.choice(len(pool.spans), size=limit, replace=False)]
        spans = spans[np.argsort(spans[:, 1])]
        final_id = self.chars.index(FINAL)
        originals, swapped = [], []
        for i in range(0, len(spans) - 1, 2):
            first, other = spans[i:i + 2]
            # 错配仅比较当前问题，避免截断历史标签或把上一轮回答的差异算作问题敏感性。
            questions = []
            for row in (first, other):
                start, length = map(int, row[:2])
                prefix = pool.tokens[start:start + length]
                questions.append(prefix[np.flatnonzero(prefix == pool.user_id)[-1]:])
            width = min(len(q) for q in questions)
            width = min(width, pool.block - min(32, pool.block // 2))
            prompts = [np.concatenate([q[s] for s in prompt_ranges([0], len(q), width)])
                       for q in questions]
            if np.array_equal(*prompts):
                continue
            for j, row in enumerate((first, other)):
                start, length, size = map(int, row)
                pos = start + length
                # 条件中给定 final，诊断只计回答正文，排除固定标记和已知思考。
                target = pool.tokens[pos:pos + size]
                final = np.flatnonzero(target == final_id)[0]
                answer = target[final:min(size - 1, final + 1 + min(32, pool.block // 2))]
                originals.append((np.concatenate((prompts[j], answer)), width))
                swapped.append((np.concatenate((prompts[1 - j], answer)), width))
        for i in range(0, len(originals), self.batch_size):
            end = i + self.batch_size
            yield pool.padded(originals[i:end]), pool.padded(swapped[i:end])
