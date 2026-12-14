import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
import bot
from kb.local import load_local_chunks,load_faq

ROOT=Path(__file__).resolve().parents[1]

def test_latest_knowledge_has_only_new_set():
    directory=ROOT/"data/kb_source"
    chunks=load_local_chunks(directory)
    faq=load_faq(directory)
    ids={x["doc_id"] for x in chunks}
    assert ids=={f"KB-{i:03d}" for i in range(15,25)}
    assert len(chunks)==10 and len(faq)==36
    assert len({json.loads(x)["id"] for x in (directory/"qa_pairs.jsonl").read_text().splitlines() if x.strip()})==36
    assert all(set(x["refs"])<=ids for x in faq)

@pytest.mark.parametrize("wiki_fails",[False,True])
def test_digest_primary_saved_before_best_effort_wiki(tmp_path,monkeypatch,wiki_fails,caplog):
    obj=object.__new__(bot.Bot)
    obj.cfg=SimpleNamespace(data_dir=tmp_path,digest_folder_token="folder",kb_qa_doc_id="wiki")
    events=[]
    def append(doc,lines):
        events.append(doc)
        if doc=="wiki" and wiki_fails:raise RuntimeError("SYNTHETIC-SECRET")
    obj.feishu=SimpleNamespace(docx_create=Mock(return_value="primary"),docx_append_paragraphs=append)
    monkeypatch.setattr(bot,"build_digest",lambda _:([dict(question="synthetic",count=1,sources=["unanswered"],last_ts="")],{"watermark":1}))
    monkeypatch.setattr(bot,"save_state",lambda *a:events.append("watermark"))
    ok,_=obj.run_daily_digest()
    assert ok and events==["primary","watermark","wiki"]
    assert "SYNTHETIC-SECRET" not in caplog.text
