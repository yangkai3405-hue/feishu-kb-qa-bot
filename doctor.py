"""联调自检：python main.py doctor

逐项检查配置完整性、飞书 token、知识库文档可读性、多维表格字段完整性、
LLM/Embedding 连通性。全部通过返回 0，否则返回 1——拿到凭据后跑一次就知道差什么。
"""
import logging

from config import Config
from feishu.client import FeishuClient, FeishuApiError
from referral import schema as S
from kb.sync import parse_doc_token

log = logging.getLogger(__name__)

# 主表必须存在的字段（机器人读写依赖）
REQUIRED_FIELDS = [
    S.F_CANDIDATE, S.F_POSITION, S.F_REFERRER, S.F_STATUS,
    S.F_TIME, S.F_HISTORY, S.F_NOTE, S.F_FOLLOWER, S.F_CONTACT,
]

# 字段类型校验（A03 增强）：机器人按固定形态写入，类型不符会在运行时静默失败。
# 飞书字段 type 代码：1 文本 2 数字 3 单选 4 多选 5 日期 11 人员 13 电话
# 机器人写入形态（见 referral/service.py）：
#   内推人 → [{"id": open_id}]（人员字段）；推荐时间 → 毫秒时间戳（日期字段）；其余 → 字符串
EXPECTED_TYPES = {
    S.F_CANDIDATE: {1},
    S.F_POSITION: {1, 3},
    S.F_STATUS: {1, 3},
    S.F_REFERRER: {11},
    S.F_FOLLOWER: {11},
    S.F_TIME: {5},
    S.F_HISTORY: {1},
    S.F_NOTE: {1},
    S.F_CONTACT: {1, 13},
}
POSITION_TYPES = {"岗位名称": {1, 3}, "状态": {1, 3}}

TYPE_NAMES = {1: "文本", 2: "数字", 3: "单选", 4: "多选", 5: "日期", 11: "人员", 13: "电话"}


def run_doctor(cfg: Config) -> int:
    checks: list[tuple[str, bool, str]] = []

    def check(name: str, fn):
        try:
            detail = fn()
            checks.append((name, True, detail or "OK"))
        except Exception as e:
            checks.append((name, False, str(e)[:200]))

    # 1. 配置完整性
    missing = cfg.validate()
    checks.append(("环境变量配置", not missing,
                   "已配置" if not missing else f"缺失：{', '.join(missing)}"))
    if missing:
        _report(checks)
        return 1

    client = FeishuClient(cfg.app_id, cfg.app_secret)

    # 2. 应用凭据 / token
    check("飞书应用凭据（tenant_access_token）",
          lambda: f"token 有效，长度 {len(client.tenant_access_token())}")

    # 3. 知识库文档可读性
    for token in cfg.kb_doc_tokens:
        t = parse_doc_token(token)

        def _doc(t=t):
            meta = client.docx_meta(t)
            content = client.docx_raw_content(t)
            return f"《{meta['title']}》 revision={meta['revision_id']}，{len(content)} 字"
        check(f"知识库文档可读：{t}", _doc)

    # 3.5 本地知识库目录
    if cfg.kb_local_dir:
        def _local():
            from kb.local import load_local_chunks, load_faq
            chunks = load_local_chunks(cfg.kb_local_dir)
            faq = load_faq(cfg.kb_local_dir)
            if not chunks:
                raise FeishuApiError("local_kb", "空目录", "chunks/ 下没有 .md 切片")
            return f"{len(chunks)} 个切片 / FAQ {len(faq)} 条"
        check(f"本地知识库目录（{cfg.kb_local_dir}）", _local)

    # 4. 多维表格字段完整性与类型匹配
    def _bitable():
        field_list = client.bitable_list_fields(
            cfg.bitable_app_token, cfg.bitable_table_id)
        fields = {f["field_name"]: f for f in field_list}
        missing_f = [f for f in REQUIRED_FIELDS if f not in fields]
        if missing_f:
            raise FeishuApiError("bitable", "字段缺失", f"缺少字段：{', '.join(missing_f)}")
        wrong = []
        for name, allowed in EXPECTED_TYPES.items():
            ftype = fields[name].get("type")
            if ftype not in allowed:
                want = "/".join(TYPE_NAMES.get(t, str(t)) for t in sorted(allowed))
                got = TYPE_NAMES.get(ftype, str(ftype))
                wrong.append(f"{name}（应为{want}，实际{got}）")
        if wrong:
            raise FeishuApiError("bitable", "字段类型不符",
                                 f"机器人按固定形态写入，类型不符会写表失败：{'；'.join(wrong)}")
        return f"字段完整且类型匹配（共 {len(fields)} 个）"
    check(f"内推多维表格（{cfg.bitable_table_id}）", _bitable)

    if cfg.position_table_id:
        def _positions():
            field_list = client.bitable_list_fields(cfg.bitable_app_token, cfg.position_table_id)
            fields = {f["field_name"]: f for f in field_list}
            names = set(fields)
            need = {"岗位名称", "状态"}
            miss = need - names
            if miss:
                raise FeishuApiError("bitable", "字段缺失", f"岗位表缺少：{', '.join(miss)}")
            wrong = []
            for name, allowed in POSITION_TYPES.items():
                ftype = fields[name].get("type")
                if ftype not in allowed:
                    want = "/".join(TYPE_NAMES.get(t, str(t)) for t in sorted(allowed))
                    got = TYPE_NAMES.get(ftype, str(ftype))
                    wrong.append(f"{name}（应为{want}，实际{got}）")
            if wrong:
                raise FeishuApiError("bitable", "字段类型不符", f"{'；'.join(wrong)}")
            return "岗位表字段完整且类型匹配"
        check(f"岗位表（{cfg.position_table_id}）", _positions)

    # 5. LLM 连通性（一次最小调用）
    def _llm():
        import requests as rq
        resp = rq.post(
            f"{cfg.llm_base_url.rstrip('/')}/chat/completions",
            headers={"Authorization": f"Bearer {cfg.llm_api_key}"},
            json={"model": cfg.llm_model, "max_tokens": 5,
                  "messages": [{"role": "user", "content": "回复：OK"}]},
            timeout=30)
        resp.raise_for_status()
        return f"模型 {cfg.llm_model} 可用"
    check("LLM 连通性", _llm)

    # 6. Embedding（可选）
    if cfg.embedding_model:
        def _emb():
            import requests as rq
            resp = rq.post(
                f"{cfg.embedding_base_url.rstrip('/')}/embeddings",
                headers={"Authorization": f"Bearer {cfg.embedding_api_key}"},
                json={"model": cfg.embedding_model, "input": ["测试"]},
                timeout=30)
            resp.raise_for_status()
            return f"模型 {cfg.embedding_model} 可用（语义检索已启用）"
        check("Embedding 连通性", _emb)
    else:
        checks.append(("Embedding", False,
                       "未配置 EMBEDDING_MODEL，将退化为纯关键词检索（可接受，非致命）"))

    # 7. 告警 webhook（可选）
    checks.append(("告警 webhook", bool(cfg.alert_webhook),
                   "已配置" if cfg.alert_webhook else "未配置（错误只落日志）"))

    _report(checks)
    fatal = [c for c in checks if not c[1] and not c[0].startswith(("Embedding", "告警"))]
    return 1 if fatal else 0


def _report(checks):
    print("\n===== 机器人联调体检 =====")
    for name, ok, detail in checks:
        mark = "✅" if ok else "❌"
        print(f"{mark} {name}\n   {detail}")
    print("=========================\n")
