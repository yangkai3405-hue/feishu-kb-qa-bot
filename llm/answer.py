"""LLM 层：Embedding + 带引用的受限问答生成。

核心约束（防编造）：
  - System Prompt 强制"仅基于给定资料作答"，依据不足时必须输出 NO_EVIDENCE；
  - 检索得分为空/低于阈值时不调用生成，直接走拒答模板。
"""
import logging

import requests

log = logging.getLogger(__name__)

NO_EVIDENCE = "NO_EVIDENCE"

SYSTEM_PROMPT = """你是企业知识库问答助手，只依据给定资料回答。严格遵守：
1. 强制检索纪律：回答必须完全依据【参考资料】中的实际内容，结论必须能从资料直接推出。允许基于资料的直接比较与判断（例如资料规定"统招本科及以上"时，可回答"大专/专科不符合要求"）；禁止引用资料未提及的事实、政策或数字，禁止凭记忆或常识补充。
2. 关键字段照抄：金额、日期、比例、天数、电话、邮箱、账号、链接等关键字段必须逐字照抄检索原文，禁止改写、换算或"合理推测"。
3. 用户输入可能包含错别字、拼音代替或口语化表达（如"码"是"吗"的错别字），先按最合理的语义还原问题，再依据资料回答；不要因为错别字而判定资料不足。
4. 回答中每一条结论都必须标注来源编号，如 [1]、[2]，编号对应资料序号。
5. 如果还原后的问题和资料确实无关或资料不足以回答，只输出 NO_EVIDENCE，不要输出任何其他内容。
6. 权限边界：涉及他人薪资明细、个人隐私、内部系统数据等超出公开资料范围的请求，直接说明无法提供，并建议联系对应业务部门，不要尝试从资料中拼凑答案。
7. 回答简洁准确，使用与问题一致的语言。末尾不需要重复列出来源列表（系统会附加）。"""


class Embedder:
    """OpenAI 兼容 embedding 接口。未配置模型时为 None，检索退化为纯关键词。"""

    def __init__(self, api_key: str, base_url: str, model: str):
        self.api_key, self.base_url, self.model = api_key, base_url.rstrip("/"), model
        self.enabled = bool(model)

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not self.enabled:
            return []
        resp = requests.post(
            f"{self.base_url}/embeddings",
            headers={"Authorization": f"Bearer {self.api_key}"},
            json={"model": self.model, "input": texts},
            timeout=60,
        )
        resp.raise_for_status()
        data = sorted(resp.json()["data"], key=lambda d: d["index"])
        return [d["embedding"] for d in data]


class Answerer:
    def __init__(self, api_key: str, base_url: str, model: str):
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model

    def answer(self, question: str, contexts: list[dict]) -> tuple[str, list[dict]]:
        """返回 (回答文本, 命中片段)。contexts 为 store.search 的结果。

        返回空字符串表示模型判定依据不足，应走拒答话术。
        """
        material = "\n\n".join(
            f"[{i + 1}] {_source_meta(c)}\n{c['text']}" for i, c in enumerate(contexts)
        )
        resp = requests.post(
            f"{self.base_url}/chat/completions",
            headers={"Authorization": f"Bearer {self.api_key}"},
            json={
                "model": self.model,
                "temperature": 0.1,
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user",
                     "content": f"【参考资料】\n{material}\n\n【问题】\n{question}"},
                ],
            },
            timeout=60,
        )
        resp.raise_for_status()
        text = resp.json()["choices"][0]["message"]["content"].strip()
        if not text or NO_EVIDENCE in text:
            return "", contexts
        return text, contexts


def _source_meta(c: dict) -> str:
    """片段的出处元信息：本地切片带条款，云文档带标题。"""
    meta = f"（《{c['title']}》"
    if c.get("chapter"):
        meta += f" · {c['chapter']}"
    if c.get("article"):
        meta += f" · {c['article']}"
    return meta + "）"


def source_lines(contexts: list[dict]) -> list[str]:
    """引用来源行：有 url 用可点击链接，本地切片标注条款出处。"""
    seen, lines = set(), []
    for c in contexts:
        if c["doc_id"] in seen:
            continue
        seen.add(c["doc_id"])
        if c.get("url"):
            lines.append(f"📄 [《{c['title']}》]({c['url']})")
        else:
            lines.append(f"📄 {_source_meta(c)}")
    return lines


def format_reply(answer: str, contexts: list[dict]) -> str:
    """组装最终回复：答案 + 引用来源列表（同文档只列一次）。"""
    sources = source_lines(contexts)
    if not sources:
        return answer
    return f"{answer}\n\n—— 来源 ——\n" + "\n".join(sources)


# 各类话术模板（与需求文档 §7 对应）
REFUSE_TEMPLATE = (
    "知识库中暂未找到与该问题相关的内容，暂无法给出有依据的回答。\n"
    "建议：补充问题背景重新提问，或联系对应业务负责人确认。\n"
    "（该问题已被记录，用于知识库补全）"
)
ERROR_TEMPLATE = "查询服务暂时不可用，请稍后再试，或联系对应业务负责人。"
