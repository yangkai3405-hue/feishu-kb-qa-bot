"""单元测试：分块 / 检索 / 去重 / 内推指令（Fake 客户端，不发任何真实请求）。"""
import sys
import pathlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from kb.store import KBStore, _tokenize
from kb.sync import chunk_text, parse_doc_token
from feishu.events import Deduper, strip_mention
from referral import schema as S
from referral.service import ReferralService


# ---------- 分块 ----------
def test_chunk_text_by_heading():
    text = "# 标题一\n" + "a" * 50 + "\n# 标题二\n" + "b" * 50
    chunks = chunk_text(text)
    assert len(chunks) == 2
    assert chunks[0].startswith("# 标题一")
    assert chunks[1].startswith("# 标题二")


def test_chunk_long_section():
    chunks = chunk_text("x" * 2500, max_chars=900, overlap=80)
    assert len(chunks) == 4  # 步长 = max_chars - overlap = 820，ceil(2500/820) = 4


def test_parse_doc_token():
    assert parse_doc_token("https://x.feishu.cn/docx/AbC123?from=xx") == "AbC123"
    assert parse_doc_token("https://x.feishu.cn/wiki/Wk123") == "Wk123"
    assert parse_doc_token("PlainToken9") == "PlainToken9"


# ---------- 检索 ----------
def _mk_store(tmp_path):
    store = KBStore(tmp_path / "kb.json")
    store.save([
        {"doc_id": "d1", "title": "内推制度", "text": "内推奖励在候选人入职满三个月后发放，奖金随薪资一起发。", "revision_id": 1, "embedding": None},
        {"doc_id": "d2", "title": "报销流程", "text": "差旅报销需要上传发票，走 OA 审批流。", "revision_id": 1, "embedding": None},
    ])
    return store


def test_retrieve_hit(tmp_path):
    store = _mk_store(tmp_path)
    hits = store.search("内推奖励什么时候发", top_k=3, min_score=0.2)
    assert hits and hits[0]["doc_id"] == "d1"


def test_retrieve_miss(tmp_path):
    store = _mk_store(tmp_path)
    assert store.search("公司年会几点开始", top_k=3, min_score=0.5) == []


def test_retrieve_per_doc_dedup(tmp_path):
    store = KBStore(tmp_path / "kb.json")
    store.save([
        {"doc_id": "d1", "title": "t", "text": f"内推奖励规则片段{i} 内推奖励 发放", "revision_id": 1, "embedding": None}
        for i in range(5)
    ] + [{"doc_id": "d2", "title": "t2", "text": "内推奖励发放说明 补充", "revision_id": 1, "embedding": None}])
    hits = store.search("内推奖励 发放", top_k=5, min_score=0.1)
    docs = [h["doc_id"] for h in hits]
    assert docs.count("d1") <= 2  # 同文档最多 2 片


def test_tokenize_mixed():
    words = _tokenize("内推 Reward 2026!")
    assert "内推" in words and "reward" in words and "2026" in words


# ---------- 去重 ----------
def test_deduper():
    d = Deduper()
    assert d.first_time("e1")
    assert not d.first_time("e1")
    assert d.first_time("e2")


def test_strip_mention():
    text = "@_user_1 内推奖励怎么发"
    mentions = [{"key": "@_user_1", "open_id": "ou_x", "name": "Bot"}]
    assert strip_mention(text, mentions) == "内推奖励怎么发"


# ---------- 内推指令（Fake FeishuClient）----------
class FakeFeishu:
    def __init__(self):
        self.records = []  # [{"record_id", "fields"}]
        self.alerts = []
        self.dms = []

    def send_text(self, open_id, receive_id_type, text):
        self.dms.append((open_id, text))

    def bitable_search(self, app_token, table_id, conditions=None, field_names=None, limit=20):
        def get(fields, key):
            v = fields.get(key)
            if isinstance(v, list):
                return "".join(s.get("text", "") if isinstance(s, dict) else str(s) for s in v)
            return v or ""
        out = []
        for r in self.records:
            f = r["fields"]
            ok = True
            for c in (conditions or []):
                if get(f, c["field"]) not in (c["value"] if isinstance(c["value"], list) else [c["value"]]):
                    ok = False
                    break
            if ok:
                out.append(r)
        return out[:limit]

    def bitable_create(self, app_token, table_id, fields):
        self.records.append({"record_id": f"rec{len(self.records) + 1}", "fields": dict(fields)})
        return {"record_id": f"rec{len(self.records)}"}

    def bitable_update(self, app_token, table_id, record_id, fields):
        for r in self.records:
            if r["record_id"] == record_id:
                r["fields"].update(fields)
                return r
        raise KeyError(record_id)

    def send_alert(self, text):
        self.alerts.append(text)


class _Any:
    def __getattr__(self, name):
        return ""


def _svc():
    fake = FakeFeishu()
    cfg = _Any()
    cfg.bitable_app_token = "app"
    cfg.bitable_table_id = "tbl"
    cfg.position_table_id = ""
    cfg.hr_open_ids = set()
    cfg.admin_open_ids = {"ou_admin"}
    return ReferralService(fake, cfg), fake


def H(svc, *args):
    """handle 返回 (text, card)，测试只关心文本。"""
    return ReferralService.handle(svc, *args)[0]


def test_create_missing_args():
    svc, _ = _svc()
    assert "格式示例" in H(svc, "/新增内推", "ou_u", "用户abc123")


def test_create_and_dup():
    svc, fake = _svc()
    out = H(svc, "/新增内推 张三 前端开发", "ou_u", "用户abc123")
    assert "已登记" in out and len(fake.records) == 1
    out2 = H(svc, "/新增内推 张三 前端开发", "ou_u", "用户abc123")
    assert "已有在途记录" in out2 and len(fake.records) == 1


def test_query_progress():
    svc, fake = _svc()
    H(svc, "/新增内推 李四 后端", "ou_u", "用户abc123")
    out = H(svc, "/进度 李四", "ou_u", "用户abc123")
    assert "当前进度" in out and "简历待筛选" in out
    assert "未查询到" in H(svc, "/进度 王五", "ou_u", "用户abc123")


def test_update_permission_and_flow():
    svc, fake = _svc()
    H(svc, "/新增内推 赵六 测试", "ou_u", "用户abc123")
    # 越权（发送者名字不是内推人，也不是 HR/管理员）
    out = H(svc, "/更新进度 赵六 一面", "ou_other", "用户xyz789")
    assert "仅内推人" in out
    # 内推人本人更新
    out = H(svc, "/更新进度 赵六 一面 已约周四", "ou_u", "用户abc123")
    assert "进度已更新" in out
    f = fake.records[0]["fields"]
    assert S._plain(f[S.F_STATUS]) == "一面"
    assert "创建→简历待筛选" in S._plain(f[S.F_HISTORY])
    assert "简历待筛选→一面" in S._plain(f[S.F_HISTORY])


def test_invalid_status():
    svc, _ = _svc()
    H(svc, "/新增内推 赵六 测试", "ou_u", "用户abc123")
    assert "无效进度" in H(svc, "/更新进度 赵六 随便", "ou_u", "用户abc123")


def test_history_format():
    h = S.append_history("", "张三", "", "简历待筛选", "首次登记")
    assert "创建→简历待筛选" in h and "首次登记" in h
    h2 = S.append_history(h, "李四", "简历待筛选", "一面")
    assert h2.count("\n") == 1


def test_p2p_contact_visibility():
    """私聊中：内推人本人可见联系方式，无关者不可见。"""
    svc, fake = _svc()
    fake.records.append({"record_id": "rec1", "fields": {
        S.F_CANDIDATE: "钱七", S.F_POSITION: "后端", S.F_STATUS: "一面",
        S.F_CONTACT: "qian@example.com",
        S.F_REFERRER: [{"id": "ou_owner"}],
    }})
    # 内推人本人私聊 → 可见联系方式
    out = svc.handle("/进度 钱七", "ou_owner", "内推人甲", chat_type="p2p")[0]
    assert "qian@example.com" in out
    # 无关者私聊 → 不可见且提示权限
    out = svc.handle("/进度 钱七", "ou_stranger", "路人乙", chat_type="p2p")[0]
    assert "qian@example.com" not in out and "仅该记录的内推人" in out
    # 群聊中即使是内推人本人也不可见（群内不暴露候选人信息）
    out = svc.handle("/进度 钱七", "ou_owner", "内推人甲", chat_type="group")[0]
    assert "qian@example.com" not in out


def test_parse_message_sdk_objects():
    """SDK 事件里 id 是 UserId 对象而非 dict——回归修复解析崩溃。"""
    from types import SimpleNamespace
    from feishu.events import parse_message

    class UserId:
        open_id = "ou_abc"

    event = SimpleNamespace(
        header=SimpleNamespace(event_id="evt-1"),
        event=SimpleNamespace(
            message=SimpleNamespace(
                message_id="om_1", chat_type="group", chat_id="oc_g",
                message_type="text",
                content='{"text":"@_user_1 内推规则"}',
                mentions=[SimpleNamespace(key="@_user_1", id=UserId(), name="机器人")],
            ),
            sender=SimpleNamespace(sender_id=UserId()),
        ),
    )
    msg = parse_message(event)
    assert msg.sender_open_id == "ou_abc"
    assert msg.mentioned_bot and msg.mentions[0]["open_id"] == "ou_abc"
    assert msg.text == "@_user_1 内推规则"


def test_qa_card_has_feedback_buttons():
    """问答回复卡片必须带 已解决/未解决 按钮，value 携带问题与命中文档。"""
    from feishu.cards import qa_card
    card = qa_card("答案", [{"doc_id": "KB-011", "title": "奖励标准表"}], "内推奖励多少钱")
    actions = [e for e in card["elements"] if e.get("tag") == "action"]
    assert len(actions) == 1 and len(actions[0]["actions"]) == 2
    v = actions[0]["actions"][0]["value"]
    assert v["action"] == "qa_feedback" and v["verdict"] == "solved"
    assert v["q"] == "内推奖励多少钱" and "KB-011" in v["docs"]


def test_education_question_retrieval_chain(tmp_path):
    """「可以内推大专吗」回归：大专↔本科语义鸿沟必须能被同义词桥接（2026-12-04 实测漏答）。"""
    import json as _json
    from kb.store import KBStore, expand_words, _tokenize, STOPWORDS
    from kb.local import FaqIndex

    # 同义词桥接：大专 -> 统招本科/第一学历
    chunks = [{
        "doc_id": "KB-008", "title": "被推荐人资格要求", "text": "第一学历须为公办学校统招本科及以上学历，学信网双证可查。",
        "index_text": "第一学历 资格要求 统招本科 学信网 双证 学历 空窗期 第一学历须为公办学校统招本科及以上学历",
    }]
    (tmp_path / "kb.json").write_text(_json.dumps(chunks, ensure_ascii=False), encoding="utf-8")
    store = KBStore(tmp_path / "kb.json")
    hits = store.search("可以内推大专吗", 3, 0.35)
    assert hits and hits[0]["doc_id"] == "KB-008"

    # FAQ 双路打分：原始词路径（问法一致）与扩展词路径（变体）都能直答
    faq = FaqIndex([{"question": "可以内推大专吗？大专专科学历能内推吗？",
                     "answer": "不可以。第一学历须为统招本科及以上。", "refs": []}])
    hit = faq.match("可以内推大专吗")
    assert hit and "不可以" in hit["answer"]
    assert faq.match("大专可以内推吗")

    # 停用词碎片不再稀释分数
    w = expand_words(_tokenize("内推流程是怎样的"))
    assert "流程" in w and "是怎" not in w and "怎样" not in w
    assert "可以" in STOPWORDS


def test_search_relative_filtering(tmp_path):
    """相对过滤回归：弱相关片段不能混进 LLM 上下文（2026-12-04 实测导致误拒答）。"""
    import json as _json
    from kb.store import KBStore
    chunks = [
        {"doc_id": "D1", "title": "强相关", "text": "x", "index_text": "统招本科 学历 第一学历 资格要求 学信网 双证 毕业证 学位证 空窗期 公办学校"},
        {"doc_id": "D2", "title": "弱相关", "text": "x", "index_text": "职位发布 企业微信 邮件 海报 达人之家 招聘 岗位 渠道 形式 定期"},
    ]
    (tmp_path / "kb.json").write_text(_json.dumps(chunks, ensure_ascii=False), encoding="utf-8")
    store = KBStore(tmp_path / "kb.json")
    hits = store.search("统招本科学历要求", 5, 0.0)
    assert hits[0]["doc_id"] == "D1"
    assert all(h["doc_id"] != "D2" for h in hits)  # 弱相关块被相对过滤丢弃


def test_feedback_recording(tmp_path):
    """反馈与拒答留痕：写入 JSONL 且可回读。"""
    from kb.feedback import record_feedback, record_unanswered, load_feedback
    record_feedback(tmp_path, "solved", "内推奖励多少钱", "ou_x", ["KB-011"], "oc_g")
    record_feedback(tmp_path, "unsolved", "试用期多久", "ou_x", [], "oc_g")
    record_unanswered(tmp_path, "食堂几点开饭", "ou_y")
    items = load_feedback(tmp_path)
    assert len(items) == 2 and items[0]["verdict"] == "solved"
    assert (tmp_path / "unanswered.jsonl").exists()


def test_digest_aggregation_and_watermark(tmp_path):
    """未解答汇总：增量聚合、重复问题合并计数、已解决反馈不计入、水位线不重复。"""
    from kb.feedback import record_feedback, record_unanswered
    from kb.digest import build_digest, save_state, load_state, render_digest_lines
    record_unanswered(tmp_path, "内推奖金什么时候发", "ou_a")
    record_unanswered(tmp_path, "内推奖金什么时候发？", "ou_b")   # 归一化后同一问题
    record_unanswered(tmp_path, "试用期社保怎么交", "ou_c")
    record_feedback(tmp_path, "solved", "已解决的问题不该出现", "ou_d", [])
    record_feedback(tmp_path, "unsolved", "内推奖金什么时候发", "ou_d", [])
    items, state = build_digest(tmp_path)
    assert len(items) == 2
    top = items[0]
    assert "内推奖金" in top["question"] and top["count"] == 3
    assert top["sources"] == ["unanswered", "unsolved"]
    # 水位线推进后不重复汇总
    save_state(tmp_path, state)
    assert load_state(tmp_path) == state
    items2, _ = build_digest(tmp_path)
    assert items2 == []
    # 渲染：包含高频问题与处理建议
    lines = render_digest_lines(items)
    assert any("内推奖金" in ln and "3 次" in ln for ln in lines)
    assert any("qa_pairs.jsonl" in ln for ln in lines)

