"""追问判定回归：短独立问题不得被误判为追问。"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import bot


def test_short_standalone_question_is_not_followup():
    assert bot.is_followup_question("怎么操作") is False
    assert bot.is_followup_question("报销怎么提交") is False


def test_real_followups_are_detected():
    assert bot.is_followup_question("那入职呢") is True
    assert bot.is_followup_question("还有其他的吗") is True
    assert bot.is_followup_question("再具体点") is True


def test_full_sentence_ending_with_ne_is_not_followup():
    assert bot.is_followup_question("那这个制度具体是怎样的呢") is False


def _fake_bot(tmp_path, captured):
    b = object.__new__(bot.Bot)
    b._last_q = {}
    b._smalltalk_at = {}
    b.faq = None
    b.embedder = SimpleNamespace(enabled=False)
    b.store = SimpleNamespace(
        search=lambda q, *a, **k: [{"doc_id": "D1", "title": "制度", "text": "依据"}],
        load=lambda: [],
    )

    def answer(q, ctx):
        captured["q"] = q
        return "答", ctx

    b.answerer = SimpleNamespace(answer=answer)
    b.cfg = SimpleNamespace(data_dir=tmp_path, top_k=5, min_score=0.0)
    return b


def test_qa_does_not_prepend_previous_question(tmp_path):
    captured = {}
    b = _fake_bot(tmp_path, captured)
    b._last_q["ou_u"] = ("年假怎么申请", 9e18)
    b.qa("怎么报销", "ou_u")
    assert captured["q"] == "怎么报销"


def test_qa_still_merges_real_followup(tmp_path):
    captured = {}
    b = _fake_bot(tmp_path, captured)
    b._last_q["ou_u"] = ("年假怎么申请", 9e18)
    b.qa("那病假呢", "ou_u")
    assert "年假怎么申请" in captured["q"]
    assert "那病假呢" in captured["q"]
