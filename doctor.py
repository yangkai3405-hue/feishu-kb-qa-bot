"""联调自检：python main.py doctor

逐项检查配置完整性、飞书 token、知识库文档可读性、LLM/Embedding 连通性。
全部通过返回 0，否则返回 1。
"""
import logging

from config import Config
from feishu.client import FeishuClient, FeishuApiError
from kb.sync import parse_doc_token

log = logging.getLogger(__name__)


def run_doctor(cfg: Config) -> int:
    """按启动链路做最小连通性检查。"""
    checks: list[tuple[str, bool, str]] = []

    def check(name, fn):
        try:
            detail = fn()
            checks.append((name, True, detail))
        except Exception as e:
            checks.append((name, False, str(e)))

    missing = cfg.validate()
    checks.append(("配置完整性", not missing,
                   "全部必填项已配置" if not missing else "缺少：" + "、".join(missing)))

    client = FeishuClient(cfg.app_id, cfg.app_secret)

    def _token():
        data = client._tenant_token()
        if not data:
            raise FeishuApiError("token", "空响应", "未返回 tenant_access_token")
        return "飞书凭据可用"
    check("飞书凭据", _token)

    if cfg.kb_doc_tokens:
        def _docs():
            details = []
            for raw in cfg.kb_doc_tokens:
                token = parse_doc_token(raw)
                meta = client.docx_meta(token)
                details.append(f"{meta.get('title', '')}({token})")
            return "、".join(details)
        check("云文档知识库", _docs)

    if cfg.kb_wiki_space_id:
        def _wiki():
            nodes = client.wiki_list_space_nodes(cfg.kb_wiki_space_id)
            return f"{len(nodes)} 个节点可读"
        check("知识空间", _wiki)

    if cfg.kb_local_dir:
        def _local():
            chunks = list((cfg.kb_local_dir / "chunks").glob("*.md"))
            if not chunks:
                raise FeishuApiError("local_kb", "空目录", "chunks/ 下没有 .md 切片")
            return f"{len(chunks)} 个切片"
        check(f"本地知识库目录（{cfg.kb_local_dir}）", _local)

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
