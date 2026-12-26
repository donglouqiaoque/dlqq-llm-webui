# -*- coding: utf-8 -*-
"""仅供官方 OpenAI 的 Agent/QQ 请求使用的本地工具检索。"""
from collections import Counter
import json
import math
import re

from tools import agent_tools


LIMIT = 128
SEARCH = "tool_search"


def _tokens(text):
    """保留英文标识符的分词和相邻汉字，兼顾工具名、中文描述与参数名。"""
    for word in re.findall(r"[a-z0-9]+|[\u3400-\u9fff]+", text.lower()):
        if word.isascii():
            yield word
        else:
            yield from word
            for i in range(len(word) - 1):
                yield word[i:i + 2]


def _rank(entries, query):
    """精确工具名优先，其余按 BM25 排序，同分时用稳定的公共名。"""
    if query == "*":
        return sorted(entries)
    exact = [name for name in entries
             if query.lower() in (name.lower(), name.split("__", 2)[-1].lower())]
    if exact:
        return sorted(exact)
    terms = set(_tokens(query))
    if not terms:
        return []
    counts = {}
    freq = Counter()
    for name, tool in entries.items():
        fn = tool["function"]
        raw = name.split("__", 2)[-1]
        fields = (fn.get("parameters") or {}).get("properties") or {}
        doc = Counter(_tokens(" ".join([raw, raw, name, fn.get("description") or "",
                                         " ".join(fields)])))
        counts[name] = doc
        freq.update(doc.keys() & terms)
    avg = sum(doc.total() for doc in counts.values()) / len(counts) or 1
    scores = {}
    for name, doc in counts.items():
        weight = 1.2 * (0.25 + 0.75 * doc.total() / avg)
        score = sum(math.log((len(counts) + 1) / (freq[t] + 0.5)) *
                    doc[t] * 2.2 / (doc[t] + weight) for t in terms if doc[t])
        if score:
            scores[name] = score
    return sorted(scores, key=lambda n: (-scores[n], n))


class ToolSearch:
    """每轮独立。只持有本次获准挂载的 MCP 定义，不启动服务器、不执行 MCP。"""
    def __init__(self):
        self.catalog = {}
        self.loaded = {}
        self.direct = []
        self.capacity = 0

    def project(self, tools, routes):
        """原始定义和路由留在快照中，检索入口只存在于本轮发给模型的目录。"""
        self.direct = []
        self.catalog = {}
        if len(tools) <= LIMIT:
            self.loaded.clear()
            return tools
        sources = set()
        for tool in tools:
            name = tool["function"]["name"]
            route = routes.get(name) or {}
            if route.get("server_id") == agent_tools.LOCAL_SERVER_ID:
                self.direct.append(tool)
            elif route.get("server_id"):
                self.catalog[name] = tool
                sources.add(name.split("__", 2)[1] if name.startswith("mcp__") else "MCP")
        self.capacity = LIMIT - len(self.direct) - 1
        if self.capacity < 1 or not self.catalog:
            raise ValueError("OpenAI 请求没有可用的 MCP 工具检索槽位")
        self.loaded = {n: cid for n, cid in self.loaded.items() if n in self.catalog}
        self._trim()
        self.direct.append({"type": "function", "function": {
            "name": SEARCH,
            "description": (
                f"搜索并加载已启用的 {len(self.catalog)} 个 MCP 工具，来源为 "
                + ", ".join(sorted(sources))[:400] +
                "。执行文件、命令、联网、设备或其他外部操作前，先按需要搜索。"
                "匹配的工具将在下一次请求中可调用。可多次搜索，搜索本身不执行任何操作。"),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "简短关键词、工具名或 * 列举全部"},
                    "limit": {"type": "integer", "description": "返回数量，默认 8，最多 16"},
                    "offset": {"type": "integer", "description": "翻页偏移，默认 0"},
                },
                "required": ["query"], "additionalProperties": False,
            },
        }})
        return self.definitions()

    def _trim(self):
        while len(self.loaded) > self.capacity:
            del self.loaded[next(iter(self.loaded))]

    def definitions(self):
        return self.direct + [self.catalog[n] for n in self.loaded]

    def run(self, args, call_id):
        query = args.get("query")
        limit, offset = args.get("limit", 8), args.get("offset", 0)
        if (not isinstance(query, str) or not query.strip() or len(query) > 512 or
                type(limit) is not int or type(offset) is not int or limit <= 0 or offset < 0):
            return "请提供简短的 query，limit 为正整数，offset 为非负整数。", True
        matches = _rank(self.catalog, query.strip())
        names = matches[offset:offset + min(16, limit, self.capacity)]
        for name in names:
            # 同一工具只声明一次。重复检索延长它的保留时间。
            original = self.loaded.pop(name, call_id)
            self.loaded[name] = original
        self._trim()
        return json.dumps({"loaded": names, "total": len(matches),
                           "next_offset": offset + len(names) if names and
                           offset + len(names) < len(matches) else None},
                          ensure_ascii=False), False
