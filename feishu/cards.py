"""飞书消息卡片构建（lark_md 卡片）。

设计：所有卡片自带降级路径——调用方持有等价纯文本，卡片发送失败时回退文本。
"""
import datetime

from referral import schema as S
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
    """已解决/未解决按钮：value 携带问题摘要与命中文档，回调无需查内存。"""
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
        "header": {"title": {"tag": "plain_text", "content": "📖 内推答疑"}, "template": "blue"},
        "elements": elements,
    }
    card["elements"].append({"tag": "hr"})
    card["elements"].append(
        {"tag": "note", "elements": [{"tag": "plain_text",
         "content": f"由知识库生成 · {datetime.datetime.now().strftime('%Y-%m-%d %H:%M')}"}]})
    return card


def progress_card(fields: dict) -> dict:
    """进度查询卡片（不含联系方式，脱敏）。"""
    candidate = S._plain(fields.get(S.F_CANDIDATE)) or "未知"
    status = S._plain(fields.get(S.F_STATUS)) or "未知"
    template = "green" if status in ("Offer", "已入职") else (
        "red" if status == S.TERMINAL_BAD else "blue")
    history = S._plain(fields.get(S.F_HISTORY)) or "暂无更新记录"
    return _card(
        f"📋 内推进度：{candidate}", template,
        [
            f"**💼 岗位**：{S._plain(fields.get(S.F_POSITION)) or '未知'}",
            f"**📌 当前进度**：{status}",
            f"**🧑‍💼 跟进人**：{S._person(fields.get(S.F_FOLLOWER))}",
            f"**🤝 内推人**：{S._person(fields.get(S.F_REFERRER))}",
            f"**🕒 最近更新**：{S._plain(fields.get(S.F_UPDATED_AT)) or '未知'}",
            f"**📝 更新历史**：\n{history}",
        ],
        note="联系方式已按权限策略隐藏，如需查看请联系 HR",
    )


def stats_card(month: str, total_this_month: int, in_flight: int,
               distribution: list[tuple[str, int]], top_referrers: list[tuple[str, int]]) -> dict:
    """内推统计卡片。"""
    lines = [
        f"**📅 {month} 新增内推**：{total_this_month} 人",
        f"**🔄 在途**：{in_flight} 人",
    ]
    if distribution:
        lines.append("**📌 状态分布**：\n" +
                     "\n".join(f"- {s}：{n}" for s, n in distribution))
    if top_referrers:
        lines.append("🏆 **本月内推榜**：\n" +
                     "\n".join(f"{i + 1}. {name}（{n} 人）" for i, (name, n) in enumerate(top_referrers)))
    return _card("📊 内推统计", "turquoise", lines,
                 note=f"统计时间：{datetime.datetime.now().strftime('%Y-%m-%d %H:%M')}")
