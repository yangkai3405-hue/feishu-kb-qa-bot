"""知识库同步：解析文档来源 -> 拉取全文 -> 分块 -> 向量化 -> 入库。

来源支持：
  - KB_DOC_TOKENS：docx/wiki 文档 token 或完整链接（wiki token 自动解析 obj_token）
  - KB_WIKI_SPACE_ID：整个知识空间的节点
增量：按 revision_id 对比，未变更的文档不重建分块、保留已有向量。
"""
import datetime
import logging
import re
import time

from feishu.client import FeishuClient
from kb.store import KBStore

log = logging.getLogger(__name__)

TOKEN_RE = re.compile(r"(?:docx|wiki)/([A-Za-z0-9]+)")


def parse_doc_token(s: str) -> str:
    """'https://x.feishu.cn/docx/abc?xx=1' 或 'abc' -> 'abc'"""
    m = TOKEN_RE.search(s)
    return m.group(1) if m else s.strip()


def chunk_text(text: str, max_chars: int = 900, overlap: int = 80) -> list[str]:
    """按标题行/段落切分后聚合到 ~max_chars，带 overlap。"""
    # 按标题（# 开头）分段
    parts, cur = [], []
    for line in text.splitlines():
        if re.match(r"\s*#+\s", line) and cur:
            parts.append("\n".join(cur))
            cur = [line]
        else:
            cur.append(line)
    if cur:
        parts.append("\n".join(cur))

    chunks = []
    for part in parts:
        part = part.strip()
        if not part:
            continue
        if len(part) <= max_chars:
            chunks.append(part)
            continue
        for i in range(0, len(part), max_chars - overlap):
            piece = part[i:i + max_chars].strip()
            if piece:
                chunks.append(piece)
    return [c for c in chunks if len(c) >= 20]


class KBSyncer:
    def __init__(self, client: FeishuClient, store: KBStore, embedder=None):
        self.client = client
        self.store = store
        self.embedder = embedder  # llm.answer.Embedder 或 None

    def sync(self, doc_tokens: list[str], wiki_space_id: str = "") -> dict:
        stats = {"total": 0, "updated": 0, "skipped": 0, "failed": 0, "removed": 0, "docs": []}
        old = {c["doc_id"]: c for c in self.store.load()}

        sources: list[tuple[str, str]] = []  # (obj_token, title)
        seen_tokens = set()

        def add_doc(token: str):
            if token in seen_tokens:
                return
            seen_tokens.add(token)
            sources.append(self._resolve(token))

        for t in doc_tokens:
            try:
                add_doc(parse_doc_token(t))
            except Exception as e:
                stats["failed"] += 1
                stats["docs"].append({"token": t, "error": str(e)})
                log.warning("解析文档来源失败 %s: %s", t, e)

        if wiki_space_id:
            try:
                for node in self.client.wiki_list_space_nodes(wiki_space_id):
                    if node.get("obj_type") == "docx" and node.get("obj_token"):
                        sources.append({
                            "obj_token": node["obj_token"],
                            "title": node.get("title", ""),
                            "node_token": node.get("node_token", ""),
                            "revision": None,
                        })
            except Exception as e:
                self.client.send_alert(f"知识库同步：遍历知识空间失败 {e}")

        new_chunks: list[dict] = []
        for src in sources:
            obj_token, title = src["obj_token"], src.get("title") or ""
            try:
                meta = self.client.docx_meta(obj_token)
                title = title or meta["title"]
                revision = meta.get("revision_id")
                old_doc = old.get(obj_token)
                if old_doc and old_doc.get("revision_id") == revision:
                    # 未变更：直接复用旧分块（保留向量）
                    new_chunks.extend([c for c in self.store.load() if c["doc_id"] == obj_token])
                    stats["skipped"] += 1
                    continue
                content = self.client.docx_raw_content(obj_token)
                pieces = chunk_text(content)
                embeddings = []
                if self.embedder and pieces:
                    embeddings = self.embedder.embed(pieces)
                for i, piece in enumerate(pieces):
                    new_chunks.append({
                        "doc_id": obj_token,
                        "title": title,
                        "text": piece,
                        "revision_id": revision,
                        "updated_at": datetime.datetime.now().isoformat(timespec="seconds"),
                        "url": f"https://feishu.cn/docx/{obj_token}",
                        "embedding": embeddings[i] if i < len(embeddings) else None,
                    })
                stats["updated"] += 1
                stats["docs"].append({"token": obj_token, "title": title, "chunks": len(pieces)})
                time.sleep(0.2)  # 轻微限速，避免触发限流
            except Exception as e:
                stats["failed"] += 1
                stats["docs"].append({"token": obj_token, "error": str(e)})
                log.warning("同步文档失败 %s: %s", obj_token, e)
                # 保留旧分块，避免权限抖动导致知识丢失
                new_chunks.extend([c for c in self.store.load() if c["doc_id"] == obj_token])

        stats["total"] = len(new_chunks)
        stats["removed"] = len(old) - len({c["doc_id"] for c in new_chunks})
        self.store.save(new_chunks)
        return stats

    def sync_local(self, kb_dir) -> dict:
        """同步本地知识库目录（chunks/*.md 一个文件一个切片 + front-matter 元数据）。"""
        from kb.local import load_local_chunks
        stats = {"total": 0, "updated": 0, "docs": []}
        chunks = load_local_chunks(kb_dir)
        if self.embedder and chunks:
            try:
                embeddings = self.embedder.embed([c["text"] for c in chunks])
                for c, e in zip(chunks, embeddings):
                    c["embedding"] = e
            except Exception as e:
                log.warning("本地知识块向量化失败，退化为关键词检索: %s", e)
        self.store.save(chunks)
        stats["total"] = len(chunks)
        stats["updated"] = len(chunks)
        stats["docs"] = [{"token": c["doc_id"], "title": c["title"]} for c in chunks]
        return stats

    def _resolve(self, token: str) -> dict:
        """wiki token 解析为真实 docx obj_token；docx token 原样返回。"""
        try:
            node = self.client.wiki_get_node(token)
            if node and node.get("obj_token"):
                return {"obj_token": node["obj_token"], "title": node.get("title", ""),
                        "node_token": token, "revision": None}
        except Exception:
            pass  # 非 wiki token（或无权限），按 docx token 处理
        return {"obj_token": token, "title": "", "node_token": "", "revision": None}
