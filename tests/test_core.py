"""核心逻辑回归：分块、检索、本地知识加载、事件去重。"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from kb.store import KBStore, _tokenize
from kb.sync import chunk_text, parse_doc_token
from kb.local import load_faq, load_local_chunks, FaqIndex
from feishu.events import Deduper, strip_mention


# ---------- 分块与 token ----------
def test_chunk_text_by_heading():
    text = "# 标题一\n" + "a" * 50 + "\n# 标题二\n" + "b" * 50
    chunks = chunk_text(text)
    assert len(chunks) == 2
    assert chunks[0].startswith("# 标题一")
    assert chunks[1].startswith("# 标题二")


def test_chunk_long_section():
    chunks = chunk_text("x" * 2500, max_chars=900, overlap=80)
    assert len(chunks) == 4


def test_parse_doc_token():
    assert parse_doc_token("https://x.feishu.cn/docx/AbC123?from=xx") == "AbC123"
    assert parse_doc_token("https://x.feishu.cn/wiki/Wk123") == "Wk123"
    assert parse_doc_token("PlainToken9") == "PlainToken9"


# ---------- 检索 ----------
def _mk_store(tmp_path):
    store = KBStore(tmp_path / "kb.json")
    store.save([
        {"doc_id": "d1", "title": "报销制度", "text": "差旅报销需要在入职后 90 天内提交发票。", "revision_id": 1, "embedding": None},
        {"doc_id": "d2", "title": "请假制度", "text": "年假需要提前 3 天申请。", "revision_id": 1, "embedding": None},
    ])
    return store


def test_retrieve_hit(tmp_path):
    store = _mk_store(tmp_path)
    hits = store.search("报销什么时候提交", top_k=3, min_score=0.2)
    assert hits and hits[0]["doc_id"] == "d1"


def test_retrieve_miss(tmp_path):
    store = _mk_store(tmp_path)
    assert store.search("公司年会几点开始", top_k=3, min_score=0.5) == []


def test_retrieve_per_doc_dedup(tmp_path):
    store = KBStore(tmp_path / "kb.json")
    store.save([
        {"doc_id": "d1", "title": "t", "text": f"报销规则片段{i} 发票 提交", "revision_id": 1, "embedding": None}
        for i in range(5)
    ] + [{"doc_id": "d2", "title": "t2", "text": "报销提交说明 补充", "revision_id": 1, "embedding": None}])
    hits = store.search("报销 发票", top_k=5, min_score=0.1)
    docs = [h["doc_id"] for h in hits]
    assert docs.count("d1") <= 2


def test_tokenize_mixed():
    words = _tokenize("报销 Expense 2026!")
    assert "报销" in words and "expense" in words and "2026" in words


# ---------- 本地知识 ----------
def _write_local_kb(tmp_path: Path):
    chunks = tmp_path / "chunks"
    chunks.mkdir()
    (chunks / "KB-001.md").write_text(
        "---\nid: KB-001\ntitle: 报销制度\nkeywords: [报销, 发票]\n---\n差旅报销需要在 90 天内提交发票。\n",
        encoding="utf-8",
    )
    (tmp_path / "qa_pairs.jsonl").write_text(
        json.dumps({"id": "Q1", "question": "报销什么时候提交", "answer": "90 天内提交发票", "refs": ["KB-001"]}, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return tmp_path


def test_local_chunks_and_faq_load(tmp_path):
    kb = _write_local_kb(tmp_path)
    chunks = load_local_chunks(kb)
    faq = load_faq(kb)
    assert [c["doc_id"] for c in chunks] == ["KB-001"]
    assert chunks[0]["text"] == "差旅报销需要在 90 天内提交发票。"
    assert len(faq) == 1 and faq[0]["refs"] == ["KB-001"]


def test_faq_match(tmp_path):
    kb = _write_local_kb(tmp_path)
    index = FaqIndex(load_faq(kb))
    hit = index.match("报销什么时候提交")
    assert hit and hit["answer"] == "90 天内提交发票"


# ---------- 事件 ----------
def test_deduper():
    d = Deduper()
    assert d.first_time("e1")
    assert not d.first_time("e1")
    assert d.first_time("e2")


def test_strip_mention():
    text = "@_user_1 报销怎么提交"
    mentions = [{"key": "@_user_1", "open_id": "ou_x", "name": "Bot"}]
    assert strip_mention(text, mentions) == "报销怎么提交"
