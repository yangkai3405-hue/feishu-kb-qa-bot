"""知识库存储与混合检索。

存储：本地 JSON（分块 + 元数据）。每块：
  {doc_id, title, text, revision_id, updated_at, embedding(list|None)}
检索：关键词得分 + 向量余弦相似度加权融合；无 embedding 模型时退化为纯关键词。
"""
import json
import logging
import math
import re
import threading
from pathlib import Path

log = logging.getLogger(__name__)

_SPLIT_RE = re.compile(r"[\s,，。.、;；:：!！?？()（）\[\]【】\"'“”·/\\|]+")


def _tokenize(text: str) -> set[str]:
    """中英文混合分词：英文按词，中文按 2-gram。"""
    words = set()
    for w in _SPLIT_RE.split(text.lower()):
        if not w:
            continue
        if re.fullmatch(r"[a-z0-9]+", w):
            words.add(w)
        else:
            words |= {w[i:i + 2] for i in range(len(w) - 1)}
    return words


# 常见口语同义扩展：问题侧词 -> 补充索引侧词（无 embedding 时弥合关键词鸿沟）
SYNONYMS = {
    "内推": ["内部", "推荐"],
    "推奖": ["奖励"],
    "多少": ["金额", "标准"],
    "少钱": ["金额", "标准"],
    "几钱": ["金额"],
    "时候": ["发放", "时间"],
    "何时": ["时间"],
    "条件": ["资格", "要求"],
    "资格": ["要求", "条件"],
    "怎么": ["流程"],
    "如何": ["流程"],
    "流程": ["步骤"],
    "发钱": ["发放"],
    "到账": ["发放", "薪资"],
    # 学历域：用户问大专/专科/硕士等，制度原文只写「统招本科及以上」，
    # 必须把问题词扩展到制度用词，否则检索永远打不中（2026-12-04 实测教训）
    "大专": ["专科", "学历", "统招本科", "第一学历"],
    "专科": ["大专", "学历", "统招本科", "第一学历"],
    "学历": ["第一学历", "统招本科", "学信网"],
    "本科": ["统招", "学历", "学信网"],
    "硕士": ["研究生", "学历", "统招本科"],
    "研究生": ["硕士", "学历", "统招本科"],
    "博士": ["学历", "统招本科"],
    "应届": ["毕业", "学历"],
    "双证": ["毕业证", "学位证", "学信网"],
}


# 疑问句填充词的 2-gram 碎片：不携带检索信息，留在查询词里只会稀释重合分数
# （「内推流程是怎样的」10 个查询词里 4 个是这类碎片，导致 0.3 分被拒答）
STOPWORDS = {"可以", "以内", "是怎", "怎样", "样的", "什么", "哪些", "请问",
             "一下", "还有", "就是", "为什", "么样", "的话", "自己", "大家", "怎样"}


def expand_words(words: set[str]) -> set[str]:
    """对问题词做同义词扩展，返回扩充后的词集（剔除停用词碎片）。"""
    out = set(words)
    for w in words:
        for extra in SYNONYMS.get(w, []):
            out |= _tokenize(extra)
    return out - STOPWORDS


class KBStore:
    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.Lock()
        self._chunks: list[dict] = []
        if path.exists():
            self._chunks = json.loads(path.read_text(encoding="utf-8"))

    def load(self) -> list[dict]:
        return list(self._chunks)

    def save(self, chunks: list[dict]):
        with self._lock:
            self._chunks = chunks
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(chunks, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.path)

    # ---------- retrieval ----------
    def search(self, query: str, top_k: int = 5, min_score: float = 0.35,
               query_embedding: list[float] | None = None) -> list[dict]:
        q_words = expand_words(_tokenize(query))
        results = []
        for c in self._chunks:
            kw = self._keyword_score(q_words, c.get("index_text") or c["text"])
            sem = 0.0
            if query_embedding and c.get("embedding"):
                sem = _cosine(query_embedding, c["embedding"])
            score = 0.4 * kw + 0.6 * sem if query_embedding else kw
            if score >= min_score:
                results.append({**c, "score": round(score, 4)})
        results.sort(key=lambda x: -x["score"])
        # 同文档多片段命中只保留最高分的 2 片，引用去重
        per_doc: dict[str, int] = {}
        final = []
        for r in results:
            n = per_doc.get(r["doc_id"], 0)
            if n < 2:
                final.append(r)
                per_doc[r["doc_id"]] = n + 1
            if len(final) >= top_k:
                break
        # 相对过滤：只把明显强相关的片段喂给 LLM。
        # 实测（2026-12-04）：5 个片段里混入 3-4 个弱相关片段时，模型会因
        # 「参考资料不足以回答」拒绝本可推断的问题（如 大专->本科及以上）；
        # top1*0.6 以下丢弃。junk 查询全部分数接近时不受影响（LLM 闸兜底拒答）。
        if final:
            strong_floor = final[0]["score"] * 0.7
            final = [r for r in final if r["score"] >= strong_floor]
        return final

    @staticmethod
    def _keyword_score(q_words: set[str], text: str) -> float:
        if not q_words:
            return 0.0
        t_words = _tokenize(text)
        overlap = len(q_words & t_words)
        return overlap / len(q_words)


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(y * y for y in b))
    if not na or not nb:
        return 0.0
    return max(0.0, dot / (na * nb))
