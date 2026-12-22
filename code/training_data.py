# -*- coding: utf-8 -*-
"""流式扫描语料、生成字符词表缓存并按批次访问内存映射。"""
import hashlib
import json
import os
import sys
import time

import numpy as np

import cache_layout
import common


# ==================================================================
# 1) 数据：字符级词表 + 一次性切成二进制（内存占用与语料大小无关）
# ==================================================================
# 1 GB 中文大约 3.5 亿字。如果像以前那样先 read() 再 encode() 成 Python 列表，
# 光这一份就要吃掉十几 GB 内存，必然 OOM。所以这里改成：
#     流式统计字频 → 分块编码 → 写 uint16 二进制 → 训练时 np.memmap 随机读
# 峰值内存只取决于单个分块（几十 MB），跟语料是 1 MB 还是 1 GB 无关。
CHUNK_CHARS = 4_000_000        # 每次读多少字符（4M 字 ≈ 16 MB 的中间数组）

USER_TAG, ASSIST_TAG = "用户：", "助手："      # 和 code/chat.py 的对话模式保持一致

# jsonl 里常见的「问 / 答」字段名，按顺序尝试
FIELD_CANDIDATES = [
    ("input", "target"), ("q", "a"), ("question", "answer"),
    ("src", "tgt"), ("instruction", "output"), ("prompt", "response"),
    ("query", "response"), ("ask", "answer"), ("title", "content"),
]


def detect_encoding(path):
    """自动识别编码 —— Windows 记事本存出来的 txt 通常是 GBK，不是 UTF-8"""
    # 按“最可能且最严格”的顺序试；utf-8-sig 放前面会把带 BOM 的文件读成无 BOM
    for enc in ("utf-8", "utf-8-sig", "gb18030", "big5"):
        try:
            with open(path, encoding=enc) as f:
                f.read(2_000_000)       # 只读前 2M 字符，足够判断常见编码
            return enc                  # 能完整解码就认为命中
        except UnicodeDecodeError:
            continue                    # 解不开就换下一种
    return None                         # 都失败，调用方会跳过这个文件


def iter_chunks(path, enc, size=CHUNK_CHARS):
    """按字符数分块读，永远不会把整个文件读进内存"""
    with open(path, encoding=enc, errors="replace") as f:   # 坏字节用 � 顶替，不中断
        while True:
            s = f.read(size)            # 一次最多读 size 个字符
            if not s:                   # 读不到内容 = 文件结束
                return
            yield s                     # 把这一块交给调用方，读完再回来要下一块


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


def detect_fields(path, enc, config):
    """从 jsonl 的前几行推断问答字段名；q_field / a_field 显式给了就校验后直接用"""
    qf, af = config["q_field"], config["a_field"]

    with open(path, encoding=enc, errors="replace") as f:
        for _ in range(50):
            line = f.readline()
            if not line:
                break
            line = line.strip()
            if not line:
                continue
            if line[:1] == "[":
                print("[数据] x 这是 JSON 数组，不是 JSONL（一行一条）")
                print("[数据]   用脚本转成一行一条再喂，或者 data_format=txt 自己拼成纯文本")
                sys.exit(1)
            try:
                obj = json.loads(line)
            except Exception:
                continue
            if not isinstance(obj, dict):
                continue
            keys = list(obj.keys())
            if qf and af:
                # 显式指定了字段就校验一下，免得写错名字后默默丢掉整个语料
                if qf not in obj or af not in obj:
                    print(f"[数据] x 指定的字段 q_field={qf} a_field={af} 不在数据里")
                    print(f"[数据]   这一行的字段是：{keys}")
                    sys.exit(1)
                return qf, af
            lower = {k.lower(): k for k in keys}
            for cq, ca in FIELD_CANDIDATES:
                if cq in lower and ca in lower:
                    return lower[cq], lower[ca]
            strs = [k for k in keys if isinstance(obj.get(k), str)]
            # 只有一段长文本的 jsonl（{"text": "..."}）当纯文本用，不加问答标签
            for k in ("text", "content", "raw_content", "document"):
                if isinstance(obj.get(k), str) and obj[k].strip():
                    return "", ""
            if len(strs) >= 2:
                return strs[0], strs[1]
            print(f"[数据] x 这一行的字段是 {keys}，找不到可用的问答字段")
            print("[数据]   用 q_field=字段名 a_field=字段名 显式指定")
            sys.exit(1)

    print("[数据] x 前 50 行都解析不出 JSON 对象，确认这是 JSONL 文件")
    print("[数据]   如果其实是纯文本，加 data_format=txt")
    sys.exit(1)


def _pick_plain(obj):
    """纯文本 jsonl 里取正文的字段"""
    for k in ("text", "content", "raw_content", "document", "input"):
        v = obj.get(k)                            # 按常见字段名依次尝试
        if isinstance(v, str) and v.strip():      # 非空字符串才算有效正文
            return v
    return None                                   # 没有正文就返回 None


def iter_text_chunks(path, enc, fmt, qf, af, stats=None):
    """按块产出纯文本。
    txt  : 原样分块读。
    jsonl: qf/af 为空 = 纯文本 jsonl（每行一段正文，原样拼）；
           否则按问答拼成「用户：…／助手：…」—— 直接喂 jsonl 会把括号引号学进文法里。
    stats: 可选 dict，用来回传 (处理条数, 坏行数)。
    """
    if fmt == "txt":
        yield from iter_chunks(path, enc)   # 纯文本不用解析，直接按块转交
        return

    n_ok = n_bad = 0                         # 成功条数 / 坏行数

    # ---- 纯文本 jsonl：一行一段，原样拼起来 ----
    if not qf and not af:
        buf, buf_len = [], 0                 # 攒够 CHUNK_CHARS 再一次性 yield
        with open(path, encoding=enc, errors="replace") as f:
            for line in f:
                line = line.strip()          # 去掉行尾换行/空白
                if not line:                 # 空行直接跳过
                    continue
                try:
                    obj = json.loads(line)   # 一行必须是一个 JSON 对象
                except Exception:
                    n_bad += 1               # 坏行计数，不中断整个文件
                    continue
                s = _pick_plain(obj) if isinstance(obj, dict) else None   # 取正文字段
                if not s:                    # 没有正文字段也当坏行
                    n_bad += 1
                    continue
                s = s.strip()                # 去掉正文两端空白
                buf.append(s + "\n")         # 每段之间补一个换行，避免粘成一句
                buf_len += len(s) + 1
                n_ok += 1
                if buf_len >= CHUNK_CHARS:   # 攒够一块就交出去
                    if stats is not None:
                        stats["ok"], stats["bad"] = n_ok, n_bad
                    yield "".join(buf)
                    buf, buf_len = [], 0     # 清空缓冲，继续下一块
        if buf:                              # 最后不足一块的尾部
            yield "".join(buf)
        if stats is not None:
            stats["ok"], stats["bad"] = n_ok, n_bad
        return

    # ---- 问答 jsonl：拼成「用户：…／助手：…」 ----
    buf, buf_len = [], 0
    with open(path, encoding=enc, errors="replace") as f:
        for line in f:
            line = line.strip()              # 去掉行尾空白
            if not line:
                continue
            try:
                obj = json.loads(line)       # 解析一行 JSON
                q = str(obj.get(qf, "") or "").strip()   # 问题字段，缺省空串
                a = str(obj.get(af, "") or "").strip()   # 答案字段，缺省空串
            except Exception:
                n_bad += 1                   # JSON 坏了，跳过
                continue
            if not q or not a:               # 问或答为空，没法组成样本
                n_bad += 1
                continue
            buf.append(f"{USER_TAG}{q}\n{ASSIST_TAG}{a}\n")   # 统一成对话格式
            buf_len += len(q) + len(a) + 8  # +8 是标签和换行的近似长度
            n_ok += 1
            if buf_len >= CHUNK_CHARS:       # 攒够一块就交出去
                if stats is not None:
                    stats["ok"], stats["bad"] = n_ok, n_bad
                yield "".join(buf)
                buf, buf_len = [], 0
    if buf:                                  # 最后一块
        yield "".join(buf)
    if stats is not None:
        stats["ok"], stats["bad"] = n_ok, n_bad


CORPUS_EXTS = (".jsonl", ".json", ".txt")


def list_corpus_files(path):
    """语料统一放在一个目录里：目录下可以放多个 .jsonl / .txt，
    按路径排序依次读取，子目录也会扫（跳过隐藏目录）。"""
    if not os.path.isdir(path):
        return []                                   # 不是目录就当没有语料
    files = []                                      # 收集所有可读的语料文件
    for root, dirs, names in os.walk(path):         # 递归遍历子目录
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))   # 跳过 .git/.cache 这类隐藏目录
        for n in sorted(names):                     # 文件名排序，保证每次读的顺序一致
            if n.lower().endswith(CORPUS_EXTS) and not n.startswith("."):
                files.append(os.path.join(root, n)) # 只收 .jsonl/.json/.txt，跳过隐藏文件
    return sorted(files)                            # 最终再按完整路径排序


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
            print(f"[数据] x 目录里没有 .jsonl / .txt：{p}")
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
    print('       请在 properties\\<配置>.properties 里写 data_path=res\\<语料目录>')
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
        qf = af = ""                                # jsonl 的问答字段名
        if fmt == "jsonl":
            qf, af = detect_fields(path, enc, config)       # 从样本行推断字段
        spec.append(dict(path=path, enc=enc, fmt=fmt, qf=qf, af=af,
                         size=os.path.getsize(path), mtime=int(os.path.getmtime(path))))
    if not spec:
        print("[数据] x 没有可用的语料文件")
        sys.exit(1)
    return spec                                     # 交给后面的统计/编码流程


def describe_spec(item):
    """一行描述：文件名 + 大小 + 格式/字段"""
    name = os.path.basename(item["path"])          # 只显示文件名，不打印完整路径
    mb = item["size"] / 1e6                        # 字节转 MB
    if item["fmt"] == "txt":
        how = "txt"                                # 纯文本
    elif not item["qf"]:
        how = "jsonl 纯文本"                       # jsonl 但没有问答字段
    else:
        how = f"jsonl 问答 {item['qf']}→{item['af']}"   # 问答 jsonl
    return f"  {name:<32} {mb:>9.1f} MB  {how}"    # 对齐成表格的一行


def count_char_freq(spec):
    """流式统计每个字符出现多少次 —— 用 numpy 一次算一整块，比 Python 循环快几百倍"""
    counts = np.zeros(0x110000, dtype=np.int64)     # 覆盖全部 Unicode 码位，下标就是码点
    done, t0 = 0, time.time()                       # 已扫描字符数 / 起始时间
    for item in spec:
        for s in iter_text_chunks(item["path"], item["enc"], item["fmt"],
                                  item["qf"], item["af"]):
            # 转成 UTF-32 再按 4 字节整数读，numpy 就能直接按码点统计
            cps = np.frombuffer(s.encode("utf-32-le", errors="ignore"), dtype="<u4")
            counts += np.bincount(cps, minlength=0x110000)   # 累加到总频次
            done += len(s)                          # 进度按字符数算
            print(f"\r[词表] 已扫描 {done:,} 字符 | {time.time() - t0:5.1f}s", end="", flush=True)
    print()                                         # 进度条换行
    return counts                                   # 长度 0x110000 的频次表


def build_vocab(counts, max_vocab):
    """按出现次数取前 max_vocab 个字符；换行/制表保留，其它控制字符丢掉。
    限制词表大小是必须的：GB 级语料里会混进几万个生僻字和符号，
    词表一大，输出层参数就爆炸，而且那些字在训练里根本学不好。"""
    idx = np.nonzero(counts)[0]                     # 所有出现过的码点
    # 保留可打印字符 + 换行(10) + 制表(9)，其它控制字符不参与训练
    keep = idx[(idx >= 32) | (idx == 10) | (idx == 9)]
    if len(keep) == 0:
        return []                                   # 没有任何可用字符
    order = keep[np.argsort(counts[keep])[::-1]]    # 按频次从高到低排序
    if max_vocab and len(order) > max_vocab:
        order = order[:max_vocab]                   # 只留前 max_vocab 个
    return [chr(int(i)) for i in order]             # 码点转回字符，顺序即 id


def tokenize_corpus(spec, chars, bin_path):
    """把语料编码成 uint16 序列写进二进制文件；词表外的字直接丢掉。
    返回 (写出的 token 数, 被丢掉的字符数, 跳过的坏行数, 解析出的条数)。"""
    codes = np.array([ord(c) for c in chars], dtype=np.uint32)   # 词表字符的码点
    order = np.argsort(codes)                       # 按码点排序，才能二分查找
    codes_sorted = codes[order]                     # 升序码点，供 searchsorted 用
    ids_of_sorted = order.astype(np.uint16)         # 排序位置 → chars 里的原 id

    total = dropped = bad_total = ok_total = 0      # 写出 token / 丢弃字符 / 坏行 / 有效条数
    t0 = time.time()
    with open(bin_path, "wb") as out:               # 直接写二进制，不经过 Python 列表
        for item in spec:
            stats = {"ok": 0, "bad": 0}             # 当前文件的解析统计
            for s in iter_text_chunks(item["path"], item["enc"], item["fmt"],
                                      item["qf"], item["af"], stats):
                # 转成 UTF-32 码点数组，一次查找一整块
                cps = np.frombuffer(s.encode("utf-32-le", errors="ignore"), dtype="<u4")
                pos = np.searchsorted(codes_sorted, cps)         # 每个字在词表里的插入位置
                np.clip(pos, 0, len(codes_sorted) - 1, out=pos)  # 防止越界
                hit = codes_sorted[pos] == cps      # 真的命中（不是被 clip 挤到边界）
                ids = ids_of_sorted[pos[hit]]       # 命中的字转成 uint16 id
                out.write(ids.tobytes())            # 连续写进 .bin
                total += len(ids)                   # 累计写出量
                dropped += len(cps) - len(ids)      # 词表外被丢掉的字符数
                msg = f"\r[编码] 已写出 {total:,} token"
                if item["fmt"] == "jsonl" and item["qf"]:
                    msg += f" | 已处理 {ok_total + stats['ok']:,} 条"
                print(f"{msg} | {time.time() - t0:5.1f}s", end="", flush=True)
            bad_total += stats["bad"]               # 汇总坏行
            ok_total += stats["ok"]                 # 汇总有效条数
    print()
    return total, dropped, bad_total, ok_total


def prepare_data(config):
    """准备训练数据：优先复用 cache；语料或词表设置变了就重建。
    data_path 只能是目录（里面放多个 .jsonl / .txt）。
    返回 (chars, bin 路径, 训练 token 数, 总 token 数)。"""
    files = resolve_corpus_files(config)                  # 先确定要读哪些文件
    spec = inspect_corpus(files, config)                    # 再确定每个文件的编码/格式/字段

    total_size = sum(x["size"] for x in spec)       # 语料总字节数，只用于打印
    is_dir = bool(config["data_path"]) and os.path.isdir(config["data_path"])
    os.makedirs(config["cache_dir"], exist_ok=True) # 缓存目录不存在就建
    common.hide_dir(config["cache_dir"])            # Windows 下默认隐藏缓存目录

    # 缓存指纹要把「目录里每个文件的名字/大小/修改时间 + 格式/字段」都算进去：
    # 往目录里新丢一个 jsonl，指纹就变，自动重新切词。
    data_root = os.path.abspath(config["data_path"]) if config["data_path"] else ""
    want = dict(
        source=data_root,                            # 语料根目录
        # 每个文件只记相对路径/大小/mtime/格式/字段，不把内容塞进指纹
        files=[[os.path.relpath(x["path"], data_root) if is_dir else os.path.basename(x["path"]),
                x["size"], x["mtime"], x["fmt"], x["qf"], x["af"]] for x in spec],
        max_vocab=config["max_vocab"],              # 词表大小也会影响编码结果
        val_frac=config["val_frac"],                # 验证集比例影响切分点
    )
    # 指纹取 md5 前 10 位，够区分不同语料/参数组合，又不会让文件名太长
    tag = hashlib.md5(json.dumps(want, sort_keys=True).encode("utf-8")).hexdigest()[:10]
    bin_path, meta_path = cache_layout.training_paths(config["cache_dir"], tag)

    meta = None                                     # 命中缓存时放 meta
    if os.path.isfile(bin_path) and os.path.isfile(meta_path):
        try:
            with open(meta_path, encoding="utf-8") as f:
                old = json.load(f)
            # 旧缓存或中断的写入也必须满足 uint16 的实际长度。
            count = old.get("total")
            if (type(count) is int and count > 0 and os.path.getsize(bin_path) == count * 2
                    and all(old.get(k) == v for k, v in want.items())):
                meta = old
        except Exception:
            meta = None                             # meta 坏了就当没缓存

    if meta:
        try:
            os.utime(meta_path, None)
        except OSError:
            pass  # Read-only caches remain usable even if the access time cannot be recorded.
        print(f"[数据] 复用缓存 {bin_path}（这份语料切过词了，跳过）")
    else:
        if is_dir:
            print(f"[数据] 语料目录 {config['data_path']}（{len(spec)} 个文件，"
                  f"共 {total_size / 1e6:.1f} MB）")
            for item in spec:
                print("[数据]" + describe_spec(item))
        else:
            print(f"[数据] 语料 {spec[0]['path']}（{total_size / 1e6:.1f} MB）")
            print("[数据]" + describe_spec(spec[0]).strip())
        counts = count_char_freq(spec)              # 第一遍：统计字频
        chars = build_vocab(counts, config["max_vocab"])   # 第二遍：按频次建字符表
        if not chars:
            print("[数据] x 语料里没有任何可用字符")
            sys.exit(1)
        print(f"[词表] 保留 {len(chars)} 个字符（上限 {config['max_vocab']}）")
        total, dropped, bad, ok = tokenize_corpus(spec, chars, bin_path)   # 第三遍：编码写盘
        if ok or bad:
            print(f"[数据] 共解析 {ok:,} 条" + (f"，跳过 {bad:,} 行（空/坏/字段缺）" if bad else ""))
        if total < 1000:                            # 少于 1000 token 基本没法训
            print(f"[数据] x 编码后只剩 {total} 个 token，太少，检查语料或字段设置")
            sys.exit(1)
        n_train = int(total * (1 - config["val_frac"]))   # 尾部留一部分做验证
        meta = dict(want, chars=chars, total=total, n_train=n_train,
                    dropped=dropped, built=time.strftime("%Y-%m-%d %H:%M:%S"))
        cache_layout.atomic_json(meta_path, meta, root=config["cache_dir"])
        print(f"[数据] 编码完成 → {bin_path}"
              f"（{os.path.getsize(bin_path) / 1e6:.1f} MB，以后直接用这份）")

    chars = meta["chars"]                           # 词表（字符 -> id 的顺序）
    total, n_train = meta["total"], meta["n_train"] # 总 token / 训练 token
    dropped = meta.get("dropped", 0)
    print(f"[数据] 词表 {len(chars)} | 总量 {total:,} token | 训练 {n_train:,}"
          f" | 验证 {total - n_train:,}"
          + (f" | 词表外丢弃 {dropped:,} 字" if dropped else ""))
    if total < 100_000:
        print(f"[警告] 语料只有 {total:,} token，偏小 —— 模型会很快背下来（过拟合）。")
        print("       建议至少 10 万 token；想看出泛化，100 万以上更好。")
    return chars, bin_path, n_train, total


class TrainingData:
    """训练图的进程内资源。只在数据准备节点执行时接触语料和缓存。"""
    def __init__(self, config):
        self.chars, path, n_train, self.total = prepare_data(config)
        self.train = np.memmap(path, dtype=np.uint16, mode="r", offset=0, shape=(n_train,))
        self.val = np.memmap(path, dtype=np.uint16, mode="r", offset=n_train * 2,
                             shape=(self.total - n_train,))
        print(f"[数据] 已内存映射 {path}（不会占用等量内存）")
        safe = min(len(self.train), len(self.val)) - 2
        if config["block_size"] > safe:
            print(f"[警告] 语料太小（训练 {len(self.train)} / 验证 {len(self.val)} token），"
                  f"block_size 从 {config['block_size']} 自动降到 {max(8, safe)}")
            config["block_size"] = max(8, safe)
        self.batch_size = config["batch_size"]
        self.block_size = config["block_size"]

    def batch(self, split):
        d = self.train if split == "train" else self.val
        B, T = self.batch_size, self.block_size
        if len(d) <= T + 1:                              # 至少要有 T+1 个 token 才能切出 x/y
            raise RuntimeError(
                f"[{split}] 可用 token 只剩 {len(d)} 个，装不下 block_size={T} 的一段。"
                f"请把 block_size 调小，或者换更大的语料。")
        # dtype 必须写 int64：Windows 上 np.random.randint 默认走 int32，
        # 语料超过 21 亿 token 时直接报 "high is out of bounds for int32"
        ix = np.random.randint(0, len(d) - T - 1, size=B, dtype=np.int64)
        x = np.stack([d[i:i + T] for i in ix]).astype(np.int64)          # 输入片段
        y = np.stack([d[i + 1:i + T + 1] for i in ix]).astype(np.int64)  # 目标是「下一个字符」
        return x, y
