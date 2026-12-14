"""通用问答链路回归：指令、有据作答、无据拒答。"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import bot
from feishu.events import InboundMessage


class FakeFeishu:
    def __init__(self):
        self.replies = []

    def reply_text(self, message_id, text):
        self.replies.append((message_id, text, "text"))

    def reply_card(self, message_id, card):
        self.replies.append((message_id, card, "interactive"))

    def send_text(self, open_id, receive_id_type, text):
        self.replies.append((open_id, text, "text"))

    def send_alert(self, text):
        self.replies.append(("alert", text, "text"))


class FakeAnswerer:
    def __init__(self):
        self.calls = []

    def answer(self, question, contexts):
        self.calls.append(question)
        return f"有据回答：{contexts[0]['text']}", contexts


def _fake_bot(tmp_path):
    b = object.__new__(bot.Bot)
    b.cfg = SimpleNamespace(
        data_dir=tmp_path, top_k=3, min_score=0.0, admin_open_ids={"ou_admin"},
        digest_folder_token="", qa_doc_id="",
    )
    b.feishu = FakeFeishu()
    b.store = SimpleNamespace(
        search=lambda q, *a, **k: [{"doc_id": "D1", "title": "制度", "text": "报销需要在 90 天内提交发票。"}],
        load=lambda: [],
    )
    b.embedder = SimpleNamespace(enabled=False)
    b.answerer = FakeAnswerer()
    b.faq = None
    b._last_q = {}
    b._smalltalk_at = {}
    return b


def _msg(text, sender="ou_u", mid="om_1"):
    return InboundMessage(mid, "p2p", "oc_p", text, sender, [], "e1")


def test_help_command():
    b = _fake_bot(Path("/tmp/feishu-generic-test"))
    reply, card = b.route("/帮助", _msg("/帮助"))
    assert "知识问答" in reply
    assert card is None


def test_qa_with_evidence_returns_answer():
    b = _fake_bot(Path("/tmp/feishu-generic-test"))
    reply, card = b.route("报销什么时候提交", _msg("报销什么时候提交"))
    assert "报销需要在 90 天内提交发票。" in reply
    assert card is not None


def test_qa_without_evidence_refuses():
    b = _fake_bot(Path("/tmp/feishu-generic-test"))
    b.store = SimpleNamespace(search=lambda q, *a, **k: [], load=lambda: [])
    reply, _ = b.route("公司年会几点开始", _msg("公司年会几点开始"))
    assert "暂未找到" in reply
    assert b.answerer.calls == []


def test_group_placeholder_then_answer():
    b = _fake_bot(Path("/tmp/feishu-generic-test"))
    msg = _msg("报销什么时候提交", chat_type="group") if False else _msg("报销什么时候提交")
    msg.chat_type = "group"
    b.on_message(msg)
    assert len(b.feishu.replies) >= 1
    assert any("正在查询" in r[1] or "报销需要" in r[1] for r in b.feishu.replies)
