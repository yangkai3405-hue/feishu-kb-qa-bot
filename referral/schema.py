"""内推多维表格字段映射与状态机（与需求文档 §5 一致）。"""

import datetime
import time as _time

# 主表字段名（多维表格里按此命名）
F_CANDIDATE = "被推荐人姓名"
F_CONTACT = "被推荐人联系方式"
F_POSITION = "岗位"
F_REFERRER = "内推人"
F_RELATION = "内推人与被推荐人关系"
F_TIME = "推荐时间"
F_STATUS = "当前进度"
F_FOLLOWER = "跟进人"
F_UPDATED_AT = "最近更新时间"     # 建议用 Bitable「修改时间」自动字段，机器人不写
F_UPDATED_BY = "更新人"
F_HISTORY = "更新历史"
F_NOTE = "备注"
F_RESUME = "简历链接"

# 进度状态机（有序）
STATUS_FLOW = [
    "简历待筛选", "筛选通过", "一面", "二面", "三面/终面",
    "Offer", "已入职", "不合适/终止",
]
TERMINAL_BAD = "不合适/终止"

# 需要写回 / 查询时用到的字段
RECORD_FIELDS = [
    F_CANDIDATE, F_POSITION, F_REFERRER, F_STATUS, F_FOLLOWER,
    F_TIME, F_HISTORY, F_NOTE, F_CONTACT,
]


def now_ms() -> int:
    """Bitable v1 日期字段要求毫秒时间戳。"""
    return int(_time.time() * 1000)


def _fmt_datetime(v) -> str:
    """毫秒时间戳/ISO 字符串 -> 'YYYY-MM-DD HH:MM'。"""
    if v is None or v == "":
        return "未知"
    if isinstance(v, (int, float)):
        try:
            return datetime.datetime.fromtimestamp(v / 1000).strftime("%Y-%m-%d %H:%M")
        except Exception:
            return str(v)
    return _plain(v) or "未知"


def record_to_summary(record: dict, *, include_contact: bool = False) -> str:
    """把 Bitable 记录格式化为用户可读文本（联系方式默认脱敏）。"""
    f = record.get("fields", record)
    history = _plain(f.get(F_HISTORY)) or "（暂无更新记录）"
    lines = [
        f"👤 被推荐人：{_plain(f.get(F_CANDIDATE)) or '未知'}",
        f"💼 岗位：{_plain(f.get(F_POSITION)) or '未知'}",
        f"📌 当前进度：{_plain(f.get(F_STATUS)) or '未知'}",
        f"🧑‍💼 跟进人：{_person(f.get(F_FOLLOWER))}",
        f"🤝 内推人：{_person(f.get(F_REFERRER))}",
        f"🕒 最近更新：{_fmt_datetime(f.get(F_UPDATED_AT))}",
        f"📝 更新历史：\n{history}",
    ]
    if include_contact and f.get(F_CONTACT):
        lines.append(f"📮 联系方式：{_plain(f.get(F_CONTACT))}")
    return "\n".join(lines)


def append_history(existing: str, operator: str, old: str, new: str, note: str = "") -> str:
    """更新历史追加一行：时间 | 操作人 | 旧状态→新状态 | 备注。"""
    import datetime
    ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    line = f"{ts} | {operator} | {old or '创建'}→{new}"
    if note:
        line += f" | {note}"
    return f"{existing}\n{line}" if existing else line


def _plain(v) -> str:
    """Bitable 字段值 -> 纯文本（兼容文本片段结构/单选/数字）。"""
    if v is None:
        return ""
    if isinstance(v, str):
        return v
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, list):  # 文本片段: [{"text": "...", "type": "text"}]
        return "".join(seg.get("text", "") if isinstance(seg, dict) else str(seg) for seg in v)
    if isinstance(v, dict):
        return v.get("text", "") or str(v)
    return str(v)


def _person(v) -> str:
    """人员字段值 -> '@姓名'。"""
    if not v:
        return "未指定"
    if isinstance(v, list):
        v = v[0] if v else None
    if isinstance(v, dict):
        return f"@{v.get('name', v.get('id', '未知'))}"
    return str(v)


def person_ids(v) -> list[str]:
    """人员字段值 -> 全部 open_id 列表（用于权限判断与私信通知）。"""
    if not v:
        return []
    if isinstance(v, dict):
        v = [v]
    return [p.get("id", "") for p in v if isinstance(p, dict) and p.get("id")]
