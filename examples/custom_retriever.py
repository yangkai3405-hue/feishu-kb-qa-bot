"""示例：替换检索后端（接 FAISS / 向量库 / 商用检索服务）。

核心约束：保持与 kb.store.KBStore.search 相同的签名与返回结构，
这样 bot.py / llm 层无需改动。

本示例用一个内存实现演示接口形状，可直接运行（python examples/custom_retriever.py）。
"""
from __future__ import annotations


class CustomRetriever:
    """自定义检索器：只需实现 search()，返回带 doc_id/title/text/score 的 dict 列表。"""

    def __init__(self, chunks: list[dict]):
        self._chunks = chunks

    def search(self, query: str, top_k: int = 5, min_score: float = 0.35,
               query_embedding: list[float] | None = None) -> list[dict]:
        # 真实实现里：这里调用 FAISS / 向量数据库 / 检索 API，
        # 并按 (doc_id, title, text, score) 组装结果。
        scored = []
        for c in self._chunks:
            score = self._score(query, c)
            if score >= min_score:
                scored.append({**c, "score": round(score, 4)})
        scored.sort(key=lambda x: -x["score"])
        return scored[:top_k]

    @staticmethod
    def _score(query: str, chunk: dict) -> float:
        # 占位：换成你的相似度计算
        q = set(query)
        t = set(chunk.get("text", ""))
        return len(q & t) / max(len(q), 1)


if __name__ == "__main__":
    store = CustomRetriever([
        {"doc_id": "D1", "title": "示例", "text": "检索结果示例"},
    ])
    print(store.search("检索示例"))
