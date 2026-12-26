# -*- coding: utf-8 -*-
"""检索改写、拆分与复核共用的 LangChain 提示链，使用项目已配置的 API 或 CLI。"""
import re

from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from pydantic import AliasChoices, BaseModel, Field, ValidationError

from core import cache_layout
from llm.llm_models import ApiChatModel, CliChatModel
from providers import cli_client, openai_client


OPENAI_APIS_FILE = cache_layout.config("openai_apis.json")
_PROMPT = ChatPromptTemplate.from_messages([("system", "{instruction}"), ("human", "{query}")])
_REWRITE = (
    "你是知识库检索查询改写器。把用户问题改写成一条简洁、具体、"
    "适合语义检索的查询。必须保留原问题的主语、行为、对象和限定条件；"
    "不得引入原问题没有的主体、法律概念、责任或处罚词。如果原问题"
    "中的关键词有多义词歧义（例如同一词在不同语境指不同对象），用极短"
    "限定语明确对象。如果原问题已经足够明确，就原样输出。只输出查询文本，"
    "不要回答问题，不要解释，不要加引号或列表。")
_REVIEW = (
    "你是知识库检索结果相关性审查器。判断每个片段是否有助于回答该问题，"
    "不要要求片段直接写出“违法/不违法”的结论；法条只写义务或责任也算相关。"
    "特别注意同词不同义，例如“植物人”不是“植物”。只输出 JSON 对象。")


class _Queries(BaseModel):
    queries: list[str]


class _Review(BaseModel):
    relevant: list[int] = Field(validation_alias=AliasChoices("relevant", "indices"))


def _parse(schema, text):
    # 接受代码围栏内的完整 JSON。截断或字段类型错误时不误判为明确的空结果。
    match = re.search(r"\{[\s\S]*\}", text)
    if match:
        try:
            return schema.model_validate_json(match.group(0), strict=True)
        except ValidationError:
            pass
    return None


def _api_for_model(model_name):
    """解析 RAG 选择的大模型。

    ``api:<id>/<model>`` 返回 OpenAI 配置和上游模型名；``cli:<provider>/<model>``
    返回 ``(None, 原模型名)``，由提示链调用 CLI 适配器。
    """
    raw = str(model_name or "").strip()
    if raw.startswith("cli:"):
        cli_client.model_info(raw)
        return None, raw
    if not raw.startswith("api:"):
        raise ValueError("RAG 页选择的大模型不是 API 或 CLI 模型")
    rest = raw[4:]
    if "/" not in rest:
        raise ValueError("RAG 页选择的大模型格式不合法")
    api_id, upstream = rest.split("/", 1)
    if not api_id or not upstream:
        raise ValueError("RAG 页选择的大模型格式不合法")
    apis = openai_client.load_apis(OPENAI_APIS_FILE)
    api = openai_client.find_api(apis, api_id)
    if not api:
        raise ValueError("RAG 页选择的大模型对应 API 配置不存在")
    return api, upstream


class RetrievalModel:
    def __init__(self, name, thinking):
        if not name:
            raise ValueError("RAG 页尚未选择用于检索的大模型，请先选择并保存")
        api, upstream = _api_for_model(name)
        if api is None:
            model = CliChatModel(model=upstream, thinking=thinking, source="RAG")
        else:
            settings = {"temperature": 0, "max_tokens": 1024}
            if thinking and thinking != "default":
                from agent.webui_agent import openai_model_thinking, openai_thinking_payload
                info = openai_model_thinking(api, upstream)
                settings.update(openai_thinking_payload(info, thinking, api=api))
            model = ApiChatModel(api=api, model=upstream).bind(**settings)
        self.chain = _PROMPT | model | StrOutputParser()

    def _ask(self, instruction, query):
        return self.chain.invoke({"instruction": instruction, "query": query}).strip()

    def rewrite(self, question):
        text = self._ask(_REWRITE, "用户问题：" + question)
        text = re.sub(r"^(检索查询|检索词|查询|关键词)[:：]\s*", "", text)
        text = re.split(r"[\r\n]+", text, maxsplit=1)[0].strip()
        text = text.strip(" \t\"'“”‘’`")
        if len(text) > 300:
            text = text[:300].strip()
        return text or question

    def decompose(self, question, max_queries):
        instruction = (
            "你是中文法律知识库的检索查询拆分器。把用户问题拆成 2～"
            f"{max_queries} 个短检索查询。要求：覆盖主体、行为、制度名称、"
            "待遇项目和法律责任；把口语合并词拆开，例如“五险一金”要拆出"
            "社会保险、住房公积金、医疗保险、失业保险等具体项目；"
            "每个查询只表达一个检索主题，不要引入原问题没有的事实，"
            "不要泛化成“法律责任”这种空词。不要回答问题，不要解释。"
            "只输出 JSON：{\"queries\":[\"短查询1\",\"短查询2\"]}。")
        parsed = _parse(_Queries, self._ask(instruction, "用户问题：" + question))
        queries = []
        for value in parsed.queries if parsed else []:
            value = value.strip().strip("\"'“”‘’`")[:60].strip()
            if value and value not in queries:
                queries.append(value)
        return queries[:max_queries]

    def review(self, question, chunks):
        lines = []
        for index, chunk in enumerate(chunks, 1):
            content = chunk.page_content.strip()
            if len(content) > 1600:
                # 法条/制度文档常把关键条放在长片段后部，截得太短会让复核误判。
                content = content[:1200] + "…" + content[-400:]
            lines.append(
                f"[{index}] 文档：{chunk.metadata.get('document') or '未知'}\n内容：{content}")
        prompt = (
            "用户问题中的词可能是多义词。只排除主题明显不同、仅共享关键词的片段；"
            "法条片段经常只规定义务、责任或处罚，不一定直接出现“违法”字样；"
            "只要片段涉及问题中的主体和行为，并包含义务、责任或处理规则，就应保留。"
            "不确定时保留。不要回答问题，不要解释，只返回 JSON："
            "{\"relevant\":[编号...]}；没有任何相关片段返回 {\"relevant\":[]}。"
            "\n\n用户问题：" + question + "\n\n候选片段：\n" +
            "\n\n".join(lines))
        text = self._ask(_REVIEW, prompt)
        parsed = _parse(_Review, text)
        values = parsed.relevant if parsed else None
        diagnostics = {"raw": text[:1200], "values": values}
        if values is None:
            return chunks, diagnostics
        indices = {i for i in values if 1 <= i <= len(chunks)}
        if values and not indices:
            return chunks, diagnostics
        return [chunk for i, chunk in enumerate(chunks, 1) if i in indices], diagnostics
