"""反馈与未答问题留痕：JSONL 追加写，用于知识库补全与回答质量复盘。"""
import datetime
import json
import threading
from pathlib import Path

_lock = threading.Lock()


def _append(path: Path, entry: dict):
    entry["ts"] = datetime.datetime.now().isoformat(timespec="seconds")
    path.parent.mkdir(parents=True, exist_ok=True)
    with _lock:
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def record_feedback(data_dir: Path, verdict: str, question: str,
                    operator: str, doc_ids: list[str], chat_id: str = "") -> dict:
    """记录卡片按钮反馈（已解决/未解决）。"""
    entry = {"type": "feedback", "verdict": verdict, "question": question,
             "operator": operator, "doc_ids": doc_ids, "chat_id": chat_id}
    _append(Path(data_dir) / "feedback.jsonl", entry)
    return entry


def record_unanswered(data_dir: Path, question: str, operator: str = "") -> dict:
    """记录知识库答不上的问题（拒答时），供知识库补全。"""
    entry = {"type": "unanswered", "question": question, "operator": operator}
    _append(Path(data_dir) / "unanswered.jsonl", entry)
    return entry


def load_feedback(data_dir: Path) -> list[dict]:
    path = Path(data_dir) / "feedback.jsonl"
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
