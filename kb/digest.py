"""未解答问题汇总：聚合 unanswered.jsonl + 「未解决」反馈，生成知识库补全清单。

增量机制：.digest_state.json 记录每个文件已处理的行数，只汇总新增条目；
汇总成功后更新状态文件，保证同一批问题不会重复出现在下一份清单里。
"""
import datetime
import json
import threading
from pathlib import Path

_lock = threading.Lock()

STATE_FILE = ".digest_state.json"


def _read_jsonl(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    return out


def _normalize(q: str) -> str:
    """问题归一化：去空白与常见标点差异，用于合并重复提问。"""
    import re
    return re.sub(r"[？?！!。，,、\s]+", "", q).lower()


def load_state(data_dir: Path) -> dict:
    path = Path(data_dir) / STATE_FILE
    if path.is_file():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    return {}


def save_state(data_dir: Path, state: dict):
    path = Path(data_dir)
    path.mkdir(parents=True, exist_ok=True)
    (path / STATE_FILE).write_text(
        json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def build_digest(data_dir: Path) -> tuple[list[dict], dict]:
    """聚合自上次汇总以来的新问题。

    返回 (items, state)：
      items: [{"question", "count", "sources", "last_ts"}]，按提问次数降序
      state: 新的处理进度（调用方在云文档写成功后 save_state 落盘）
    """
    data_dir = Path(data_dir)
    state = load_state(data_dir)
    files = {
        "unanswered.jsonl": "unanswered",   # 拒答自动留痕
        "feedback.jsonl": "unsolved",       # 「未解决」按钮反馈
    }
    merged: dict[str, dict] = {}
    new_state = dict(state)
    for fname, source in files.items():
        entries = _read_jsonl(data_dir / fname)
        done = state.get(fname, 0)
        if source == "unsolved":
            entries = [e for e in entries if e.get("verdict") != "solved"]
            # 过滤后行数与文件行数不再一一对应，改用时间戳做水位线
            done_ts = state.get(fname + ":ts", "")
            fresh = [e for e in entries if e.get("ts", "") > done_ts]
            new_max_ts = max([e.get("ts", "") for e in entries], default=done_ts)
            new_state[fname + ":ts"] = new_max_ts
        else:
            fresh = entries[done:]
            new_state[fname] = len(entries)
        for e in fresh:
            q = (e.get("question") or "").strip()
            if not q:
                continue
            key = _normalize(q)
            item = merged.setdefault(key, {
                "question": q, "count": 0, "sources": set(), "last_ts": ""})
            item["count"] += 1
            item["sources"].add(source)
            item["last_ts"] = max(item["last_ts"], e.get("ts", ""))
    items = sorted(merged.values(), key=lambda x: -x["count"])
    for it in items:
        it["sources"] = sorted(it["sources"])
    return items, new_state


def render_digest_lines(items: list[dict], now: datetime.datetime | None = None) -> list[str]:
    """渲染为云文档段落文本（每行一段）。items 为空时返回空列表。"""
    if not items:
        return []
    now = now or datetime.datetime.now()
    total_ask = sum(it["count"] for it in items)
    lines = [
        f"汇总时间：{now:%Y-%m-%d %H:%M}（自动生成，仅含上一份清单之后的新增提问）",
        f"新问题 {len(items)} 个，累计提问 {total_ask} 次。",
        "",
    ]
    for i, it in enumerate(items, 1):
        src = "、".join({"unanswered": "拒答", "unsolved": "点了未解决"}[s] for s in it["sources"])
        ts = it["last_ts"].replace("T", " ")[:16] if it["last_ts"] else ""
        line = f"{i}. {it['question']}（{src}，{it['count']} 次"
        if ts:
            line += f"，最近 {ts}"
        line += "）"
        lines.append(line)
    lines += [
        "",
        "处理建议：高频问题优先补充——",
        "· 标准问答 → 追加到 data/kb_source/qa_pairs.jsonl（一行一条 JSON：question / answer）",
        "· 需要上下文的复杂问题 → 在 data/kb_source/chunks/ 新建 md 切片",
        "· 补充后执行 /同步知识库 或等待每日自动同步生效。",
    ]
    return lines
