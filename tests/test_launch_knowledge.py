"""发布范围与汇总顺序回归。"""
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
import bot
from kb.local import load_faq, load_local_chunks

ROOT = Path(__file__).resolve().parents[1]


def test_repo_contains_only_generic_logic():
    assert not (ROOT / "referral").exists()
    assert not (ROOT / "data" / "kb_source").exists()


def test_local_kb_loader(tmp_path):
    chunks_dir = tmp_path / "chunks"
    chunks_dir.mkdir()
    (chunks_dir / "KB-001.md").write_text(
        "---\nid: KB-001\ntitle: 制度\n---\n示例正文\n", encoding="utf-8"
    )
    (tmp_path / "qa_pairs.jsonl").write_text(
        json.dumps({"question": "示例问题", "answer": "示例答案", "refs": ["KB-001"]}, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    chunks = load_local_chunks(tmp_path)
    faq = load_faq(tmp_path)
    assert chunks[0]["doc_id"] == "KB-001"
    assert faq[0]["refs"] == ["KB-001"]


def test_digest_primary_saved_before_best_effort_doc(tmp_path, monkeypatch):
    obj = object.__new__(bot.Bot)
    obj.cfg = SimpleNamespace(data_dir=tmp_path, digest_folder_token="folder", qa_doc_id="wiki")
    events = []

    def append(doc, lines):
        events.append(doc)
        if doc == "wiki":
            raise RuntimeError("SYNTHETIC-SECRET")

    obj.feishu = SimpleNamespace(
        docx_create=Mock(return_value="primary"),
        docx_append_paragraphs=append,
    )
    monkeypatch.setattr(bot, "build_digest", lambda _: ([dict(question="synthetic", count=1, sources=["unanswered"], last_ts="")], {"watermark": 1}))
    monkeypatch.setattr(bot, "save_state", lambda *a: events.append("watermark"))
    ok, _ = obj.run_daily_digest()
    assert ok and events == ["primary", "watermark", "wiki"]
