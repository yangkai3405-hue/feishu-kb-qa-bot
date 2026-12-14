"""飞书消息卡片构建（lark_md 卡片）。"""
import datetime

from llm.answer import source_lines


def _card(title: str, template: str, md_blocks: list[str], note: str = "") -> dict:
    card = {
        "config": {"wide_screen_mode": True},
        "header": {"title": {"tag": "plain_text", "content": title}, "template": template},
        "elements": [{"tag": "div", "text": {"tag": "lark_md", "content": b}} for b in md_blocks],
    }
    if note:
        card["elements"].append({"tag": "hr"})
        card["elements"].append(
            {"tag": "note", "elements": [{"tag": "plain_text", "content": note}]})
    return card


def _feedback_buttons(question: str, doc_ids: list[str]) -> dict:
    common = {"action": "qa_feedback", "q": question[:100], "docs": ",".join(doc_ids[:3])}
    return {"tag": "action", "actions": [
        {"tag": "button", "text": {"tag": "plain_text", "content": "✅ 已解决"},
         "type": "primary", "value": {**common, "verdict": "solved"}},
        {"tag": "button", "text": {"tag": "plain_text", "content": "❌ 未解决"},
         "type": "default", "value": {**common, "verdict": "unsolved"}},
    ]}


def qa_card(answer: str, contexts: list[dict], question: str = "") -> dict:
    """问答回复卡片：答案 + 引用来源 + 反馈按钮。"""
    sources = source_lines(contexts)
    blocks = [answer]
    if sources:
        blocks.append("**—— 来源 ——**\n" + "\n".join(sources))
    elements = [{"tag": "div", "text": {"tag": "lark_md", "content": b}} for b in blocks]
    if question:
        elements.append(_feedback_buttons(question, [c["doc_id"] for c in contexts]))
    card = {
        "config": {"wide_screen_mode": True},
        "header": {"title": {"tag": "plain_text", "content": "📖 知识问答"}, "template": "blue"},
        "elements": elements,
    }
    card["elements"].append({"tag": "hr"})
    card["elements"].append(
        {"tag": "note", "elements": [{"tag": "plain_text",
         "content": f"由知识库生成 · {datetime.datetime.now().strftime('%Y-%m-%d %H:%M')}"}]})
    return card
