"""追问判定回归：短独立问题不得被误判为追问（2026-12-08 串味实测）。

背景：旧逻辑用 `len(question) <= 6` 一刀切判追问，「怎么内推」（4 字）被当成
上一个问题的追问，把上一问拼进当前问题一起作答，答案串味。
修复后只有「延续词开头」或「极短且以呢结尾」才算追问。
"""
import pathlib
import sys
from types import SimpleNamespace

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import bot


def test_short_standalone_question_is_not_followup():
    """4 个字的完整问题不能被判成追问。"""
    assert bot.is_followup_question("怎么内推") is False
    assert bot.is_followup_question("内推奖励怎么发") is False
    assert bot.is_followup_question("在招岗位") is False


def test_real_followups_are_detected():
    """真追问仍要识别：延续词开头，或极短且以「呢」结尾。"""
    assert bot.is_followup_question("那硕士呢") is True
    assert bot.is_followup_question("还有其他的吗") is True
    assert bot.is_followup_question("再具体点") is True
    assert bot.is_followup_question("大专呢") is True
    assert bot.is_followup_question("博士呢") is True


def test_full_sentence_ending_with_ne_is_not_followup():
    """带完整内容的「呢」结尾长句不算省略式追问。"""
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
    """上一问「大专可以内推吗」之后问「怎么内推」，送给模型的问题不能带上一问。"""
    captured = {}
    b = _fake_bot(tmp_path, captured)
    # 先制造一个"上一问"的记忆（模拟同一用户刚问过大专问题）
    b._last_q["ou_u"] = ("大专可以内推吗", 9e18)  # 时间戳足够大，确保在有效窗口内

    b.qa("怎么内推", "ou_u")
    assert captured["q"] == "怎么内推"
    assert "大专" not in captured["q"]

    # 记忆里存的也应是原始问题，而不是被拼接的串（防滚雪球）
    assert b._last_q["ou_u"][0] == "怎么内推"


def test_qa_still_merges_real_followup(tmp_path):
    """真追问「那硕士呢」仍应承接上一问。"""
    captured = {}
    b = _fake_bot(tmp_path, captured)
    b._last_q["ou_u"] = ("大专可以内推吗", 9e18)

    b.qa("那硕士呢", "ou_u")
    assert "大专可以内推吗" in captured["q"]
    assert "那硕士呢" in captured["q"]
