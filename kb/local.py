"""本地知识库目录加载：chunks/*.md（YAML front-matter 元数据）+ qa_pairs.jsonl（FAQ）。

目录约定（与云端「RAG知识库」文件夹一致，用 lark-cli drive +pull 镜像到本地）：
  <dir>/chunks/KB-xxx-标题.md    一个文件一个切片，不二次切分
  <dir>/qa_pairs.jsonl           每行 {"id","question","answer","refs":[KB id]}
"""
import json
import logging
import re
from pathlib import Path

from kb.store import _tokenize, expand_words

log = logging.getLogger(__name__)

FM_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.S)


def parse_front_matter(text: str) -> tuple[dict, str]:
    """解析 YAML front-matter（仅 key: value / [a, b] 简单形式），返回 (meta, body)。"""
    m = FM_RE.match(text)
    if not m:
        return {}, text
    meta, body = {}, m.group(1)
    for line in m.group(1).splitlines():
        if ":" not in line:
            continue
        key, _, val = line.partition(":")
        val = val.strip()
        if val.startswith("[") and val.endswith("]"):
            items = [v.strip().strip("'\"") for v in val[1:-1].split(",")]
            meta[key.strip()] = [v for v in items if v]
        else:
            meta[key.strip()] = val
    return meta, text[m.end():].strip()


def load_local_chunks(kb_dir: Path) -> list[dict]:
    """加载 chunks/*.md，一个文件一个切片；doc_id 取 front-matter id（缺省用文件名）。"""
    chunks = []
    chunks_dir = kb_dir / "chunks"
    if not chunks_dir.is_dir():
        log.warning("本地知识库缺少 chunks/ 目录：%s", kb_dir)
        return chunks
    for path in sorted(chunks_dir.glob("*.md")):
        try:
            meta, body = parse_front_matter(path.read_text(encoding="utf-8"))
            if not body:
                continue
            title = meta.get("title") or path.stem
            chapter = meta.get("chapter", "")
            article = meta.get("article", "")
            keywords = meta.get("keywords") or []
            # 检索索引文本 = 正文 + 标题/条款/关键词（提升关键词召回；正文保持原样供引用）
            index_text = " ".join(filter(None, [body, title, chapter, article, " ".join(keywords)]))
            chunks.append({
                "doc_id": meta.get("id") or path.stem,
                "title": title,
                "chapter": chapter,
                "article": article,
                "keywords": keywords,
                "source_page": meta.get("source_page", ""),
                "text": body,
                "index_text": index_text,
                # front-matter 可配 url（如内推渠道入口等表单链接），引用行会渲染为可点击链接
                "url": meta.get("url") or None,
                "revision_id": None,
                "embedding": None,
            })
        except Exception as e:
            log.warning("解析知识块失败 %s: %s", path.name, e)
    return chunks


def load_faq(kb_dir: Path) -> list[dict]:
    """加载 qa_pairs.jsonl。"""
    path = kb_dir / "qa_pairs.jsonl"
    if not path.is_file():
        return []
    items = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
            if obj.get("question") and obj.get("answer"):
                items.append({"question": obj["question"], "answer": obj["answer"],
                              "refs": obj.get("refs") or []})
        except json.JSONDecodeError:
            log.warning("FAQ 行解析失败: %s", line[:80])
    return items


class FaqIndex:
    """FAQ 直答：问题关键词重合度达标时直接返回标准答案（比 RAG 快且稳定）。"""

    def __init__(self, items: list[dict]):
        self.items = items
        self._tokenized = [(it, _tokenize(it["question"])) for it in items]

    def match(self, question: str, min_score: float = 0.75) -> dict | None:
        """阈值较紧：FAQ 误答比不答更伤信任，不达标时交给 RAG 兜底。

        双路打分：原始词重合（问法接近时稳定命中）与扩展词重合（口语变体）
        取最大值——同义词扩展会稀释重合比例，单路打分会漏掉本可直答的问题。"""
        raw_words = _tokenize(question)
        if not raw_words:
            return None
        exp_words = expand_words(raw_words)
        best, best_score = None, 0.0
        for it, words in self._tokenized:
            raw = len(raw_words & words) / len(raw_words)
            exp = len(exp_words & words) / len(exp_words)
            score = max(raw, exp)
            if score > best_score:
                best, best_score = it, score
        return best if best_score >= min_score else None
