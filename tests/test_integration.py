"""端到端集成测试：拦截所有 HTTP 请求（Fake 飞书开放平台 + Fake LLM），
验证 @问答带引用 / 拒答 / 内推指令 / 私信通知 / 寒暄引导 全链路，无需真实凭据。"""
import sys
import pathlib
import re

import pytest
import requests

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from feishu.events import InboundMessage
from bot import Bot

DOC_TOKEN = "DocTkn1"
DOC_CONTENT = """# 内推制度与奖励
内推奖励将在候选人入职满三个月后随工资发放，奖励金额随岗位级别不同。
# 内推流程
内推人提交候选人简历后，HR 会在三个工作日内完成初筛。"""


class FakeResponse:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code
        self.text = str(payload)

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class FakeFeishuServer:
    """按 (method, url) 路由的内存版飞书 + LLM。"""

    def __init__(self):
        self.replies = []   # (message_id, text)
        self.dms = []       # (open_id, text)
        self.records = []
        self.alerts = []
        self.doc_blocks = {}  # document_id -> [段落文本]
        self.bad_fields = {}  # 测试注入：field_name -> 错误 type 代码，模拟字段类型不符

    def __call__(self, method, url, params=None, json=None, headers=None, timeout=None, **kw):
        url = url.split("?")[0]
        # ---- 认证 ----
        if url.endswith("/auth/v3/tenant_access_token/internal"):
            return FakeResponse({"code": 0, "tenant_access_token": "t-xxx", "expire": 7200})
        base = "https://open.feishu.cn/open-apis"
        # ---- im ----
        if method == "POST" and re.search(r"/im/v1/messages/[^/]+/reply$", url):
            content = json["content"]
            if isinstance(content, str):
                import json as _j
                content = _j.loads(content)
            if json.get("msg_type") == "interactive":
                parts = [content.get("header", {}).get("title", {}).get("content", "")]
                for el in content.get("elements", []):
                    if el.get("tag") == "div":
                        parts.append(el.get("text", {}).get("content", ""))
                text = "\n".join(parts)
            else:
                text = content.get("text", "")
            self.replies.append((url.split("/")[-2], text, json.get("msg_type")))
            return FakeResponse({"code": 0})
        if method == "POST" and url.endswith("/im/v1/messages"):
            self.dms.append((json["receive_id"], __import__("json").loads(json["content"])["text"]))
            return FakeResponse({"code": 0, "data": {}})
        # ---- contact ----
        m = re.search(r"/contact/v3/users/(ou_\w+)$", url)
        if m:
            return FakeResponse({"code": 0, "data": {"user": {"name": f"姓名{m.group(1)[-4:]}"}}})
        # ---- docx ----
        if method == "POST" and url.endswith("/docx/v1/documents"):
            did = f"docxNew{len(self.doc_blocks) + 1}"
            self.doc_blocks[did] = [json.get("title", "")]
            return FakeResponse({"code": 0, "data": {"document": {"document_id": did}}})
        m = re.search(r"/docx/v1/documents/(\w+)/blocks/\1/children$", url)
        if method == "POST" and m:
            did = m.group(1)
            lines = [c["text"]["elements"][0]["text_run"]["content"] for c in json["children"]]
            self.doc_blocks.setdefault(did, []).extend(lines)
            return FakeResponse({"code": 0, "data": {}})
        if re.search(rf"/docx/v1/documents/{DOC_TOKEN}$", url):
            return FakeResponse({"code": 0, "data": {"document": {"title": "内推制度与奖励", "revision_id": 7}}})
        if re.search(rf"/docx/v1/documents/{DOC_TOKEN}/raw_content$", url):
            return FakeResponse({"code": 0, "data": {"content": DOC_CONTENT}})
        # ---- bitable ----
        if method == "GET" and re.search(r"/tables/(\w+)/fields$", url):
            from referral import schema as S
            names = [S.F_CANDIDATE, S.F_POSITION, S.F_REFERRER, S.F_STATUS,
                     S.F_TIME, S.F_HISTORY, S.F_NOTE, S.F_FOLLOWER, S.F_CONTACT]
            # 与实际表结构一致的类型：人员/日期字段用真实 type 代码
            types = {S.F_REFERRER: 11, S.F_FOLLOWER: 11, S.F_TIME: 5, S.F_STATUS: 3}
            return FakeResponse({"code": 0, "data": {"items": [
                {"field_name": n, "type": self.bad_fields.get(n, types.get(n, 1))}
                for n in names]}})
        if method == "POST" and re.search(r"/tables/\w+/records/search$", url):
            return FakeResponse({"code": 0, "data": {"items": self._search(json)}})
        m = re.search(r"/tables/(\w+)/records$", url)
        if method == "POST" and m:
            rid = f"rec{len(self.records) + 1}"
            self.records.append({"record_id": rid, "fields": dict(json["fields"])})
            return FakeResponse({"code": 0, "data": {"record": {"record_id": rid}}})
        m = re.search(r"/tables/\w+/records/(\w+)$", url)
        if method == "PUT" and m:
            for r in self.records:
                if r["record_id"] == m.group(1):
                    r["fields"].update(json["fields"])
                    return FakeResponse({"code": 0, "data": {"record": r}})
            return FakeResponse({"code": 99991400, "msg": "not found"})
        # ---- 告警 webhook ----
        if "webhook" in url:
            self.alerts.append(json)
            return FakeResponse({})

        raise AssertionError(f"未模拟的请求: {method} {url}")

    # bitable 内存查询
    def _search(self, body):
        def val(fields, key):
            v = fields.get(key)
            if isinstance(v, list):
                return "".join(s.get("text", "") if isinstance(s, dict) else str(s) for s in v)
            return v or ""
        out = []
        for r in self.records:
            ok = True
            for c in (body.get("filter", {}).get("conditions") or []):
                if val(r["fields"], c["field_name"]) not in (c["value"] if isinstance(c["value"], list) else [c["value"]]):
                    ok = False
                    break
            if ok:
                out.append(r)
        return out


class FakeLLM:
    """简单可断言的 LLM：含「年会」→ NO_EVIDENCE，否则基于第一段资料作答。"""

    def __init__(self):
        self.calls = []

    def __call__(self, method, url, params=None, json=None, headers=None, timeout=None, **kw):
        if url.endswith("/chat/completions"):
            self.calls.append(json)
            question = json["messages"][-1]["content"]
            if "年会" in question:
                content = "NO_EVIDENCE"
            else:
                content = "内推奖励在候选人入职满三个月后随工资发放 [1]。"
            return FakeResponse({"choices": [{"message": {"content": content}}]})
        raise AssertionError(f"未模拟的 LLM 请求: {method} {url}")


def make_cfg(tmp_path, server, llm):
    class C:
        app_id = "cli_x"
        app_secret = "s"
        kb_doc_tokens = [DOC_TOKEN]
        kb_wiki_space_id = ""
        kb_local_dir = None
        llm_api_key = "k"
        llm_base_url = "https://llm.test/v1"
        llm_model = "fake"
        embedding_model = ""
        embedding_api_key = "k"
        embedding_base_url = "https://llm.test/v1"
        bitable_app_token = "appTkn"
        bitable_table_id = "tbl1"
        position_table_id = ""
        admin_open_ids = {"ou_admin"}
        hr_open_ids = {"ou_hr"}
        alert_webhook = "https://open.feishu.cn/webhook/x"
        digest_folder_token = "fldDigest"
        top_k = 5
        min_score = 0.35
        sync_interval_hours = 0
        from pathlib import Path as _P
        data_dir = _P(str(tmp_path))

        def validate(self=None):
            return []  # 测试环境视为配置完整
    return C()


@pytest.fixture()
def env(tmp_path, monkeypatch):
    server, llm = FakeFeishuServer(), FakeLLM()
    real_request, real_post = requests.request, requests.post

    def patched(method, url, **kw):
        if "llm.test" in url:
            return llm(method, url, **kw)
        return server(method, url, **kw)

    def patched_post(url, **kw):
        return patched("POST", url, **kw)

    monkeypatch.setattr(requests, "request", patched)
    monkeypatch.setattr(requests, "post", patched_post)
    yield Bot(make_cfg(tmp_path, server, llm)), server, llm
    monkeypatch.setattr(requests, "request", real_request)
    monkeypatch.setattr(requests, "post", real_post)


def _group_msg(bot, text, sender="ou_u", mid="om_1"):
    bot.syncer.sync(bot.cfg.kb_doc_tokens)  # 先建知识库
    bot.on_message(InboundMessage(
        message_id=mid, chat_type="group", chat_id="oc_g",
        text=f"@_user_9 {text}", sender_open_id=sender,
        mentions=[{"key": "@_user_9", "open_id": "ou_bot", "name": "内推机器人"}],
        event_id=f"evt_{mid}_{text}"))


def test_group_qa_with_citation(env):
    bot, server, llm = env
    _group_msg(bot, "内推奖励怎么发放", mid="om_a")
    assert "正在查询" in server.replies[0][1]
    final = server.replies[1][1]
    assert "入职满三个月" in final
    assert "《内推制度与奖励》" in final and f"feishu.cn/docx/{DOC_TOKEN}" in final


def test_qa_refuse_when_no_evidence(env):
    bot, server, llm = env
    _group_msg(bot, "公司年会几点开始", mid="om_b")
    final = server.replies[1][1]
    assert "暂未找到" in final  # 检索无命中 → 拒答模板
    assert llm.calls == []      # 低于阈值不调用 LLM


def test_llm_no_evidence_refuse(env):
    bot, server, llm = env
    bot.syncer.sync(bot.cfg.kb_doc_tokens)
    reply = bot.qa("内推奖励流程中年会环节是怎么回事", "ou_u")  # 检索可命中（含"内推奖励"），但 LLM 判定不足
    assert "暂未找到" in reply[0]


def test_referral_full_flow_with_notification(env):
    bot, server, llm = env
    bot.syncer.sync(bot.cfg.kb_doc_tokens)
    # 内推人登记
    _group_msg(bot, "/新增内推 张三 前端开发", sender="ou_u", mid="om_c")
    assert "已登记" in server.replies[-1][1]
    assert len(server.records) == 1
    # HR 更新进度 → 内推人收到私信
    _group_msg(bot, "/更新进度 张三 一面 已约周四", sender="ou_hr", mid="om_d")
    assert "进度已更新" in server.replies[-1][1]
    assert any("张三" in t and "简历待筛选 → 一面" in t for _, t in server.dms)
    # 查询进度（脱敏：不含联系方式）
    _group_msg(bot, "/进度 张三", sender="ou_other", mid="om_e")
    assert "一面" in server.replies[-1][1]
    assert "联系方式" not in server.replies[-1][1]


def test_smalltalk_once_per_day(env):
    bot, server, llm = env
    bot.syncer.sync(bot.cfg.kb_doc_tokens)
    bot.on_message(InboundMessage("om_x", "p2p", "oc_p", "哈哈", "ou_u", [], "e1"))
    first = server.replies[-1][1]
    assert "内推答疑机器人" in first
    bot.on_message(InboundMessage("om_y", "p2p", "oc_p", "哈哈", "ou_u", [], "e2"))
    assert server.replies[-1][1] == first  # 24h 内不重复刷屏


def test_followup_uses_context(env):
    bot, server, llm = env
    bot.syncer.sync(bot.cfg.kb_doc_tokens)
    assert "入职满三个月" in bot.qa("内推奖励怎么发放", "ou_u")[0]
    llm.calls.clear()
    bot.qa("那多久到账", "ou_u")  # 短追问应拼接上文
    sent = llm.calls[-1]["messages"][-1]["content"]
    assert "内推奖励怎么发放" in sent and "追问" in sent


def test_sync_incremental(env):
    bot, server, llm = env
    s1 = bot.syncer.sync(bot.cfg.kb_doc_tokens)
    assert s1["updated"] == 1
    s2 = bot.syncer.sync(bot.cfg.kb_doc_tokens)
    assert s2["skipped"] == 1  # revision 未变 → 跳过


def test_stats_card_admin_only(env):
    bot, server, llm = env
    bot.syncer.sync(bot.cfg.kb_doc_tokens)
    # 登记一条内推后管理员查看统计
    _group_msg(bot, "/新增内推 张三 前端开发", sender="ou_u", mid="om_s1")
    _group_msg(bot, "/统计", sender="ou_admin", mid="om_s2")
    text, msg_type = server.replies[-1][1], server.replies[-1][2]
    assert msg_type == "interactive"          # 管理员收到统计卡片
    assert "新增" in text and "在途" in text
    # 非管理员被拒绝
    _group_msg(bot, "/统计", sender="ou_u", mid="om_s3")
    assert "仅管理员" in server.replies[-1][1]


def test_digest_command_generates_cloud_doc(env):
    """管理员 /问题清单：拒答留痕 + 未解决反馈 聚合生成云文档；无新增时不生成。"""
    from kb.feedback import record_feedback
    bot, server, llm = env
    bot.syncer.sync(bot.cfg.kb_doc_tokens)
    _group_msg(bot, "公司团建去哪里", sender="ou_u", mid="om_dg1")   # 触发拒答留痕
    record_feedback(bot.cfg.data_dir, "unsolved", "内推奖金什么时候发", "ou_u", [])
    _group_msg(bot, "/问题清单", sender="ou_admin", mid="om_dg2")
    reply = server.replies[-1][1]
    assert "问题清单已生成" in reply
    # 云文档内容：两个问题都在、带处理建议
    blocks = list(server.doc_blocks.values())[0]
    assert any("公司团建去哪里" in b for b in blocks)
    assert any("内推奖金什么时候发" in b for b in blocks)
    assert any("qa_pairs.jsonl" in b for b in blocks)
    # 非管理员被拒绝
    _group_msg(bot, "/问题清单", sender="ou_u", mid="om_dg3")
    assert "仅管理员" in server.replies[-1][1]
    # 水位线已推进：再次执行无新增
    _group_msg(bot, "/问题清单", sender="ou_admin", mid="om_dg4")
    assert "没有新增" in server.replies[-1][1]


def test_doctor_all_green(env):
    """doctor 体检：凭据/文档/表格/LLM 全部连通时返回 0。"""
    from doctor import run_doctor
    bot, server, llm = env
    assert run_doctor(bot.cfg) == 0


def test_doctor_field_type_mismatch(env):
    """doctor 类型校验：内推人字段被改成文本类型时体检必须报错（机器人按人员字段写入）。"""
    from doctor import run_doctor
    from referral import schema as S
    bot, server, llm = env
    server.bad_fields = {S.F_REFERRER: 1}
    assert run_doctor(bot.cfg) == 1
    server.bad_fields = {}
    assert run_doctor(bot.cfg) == 0
