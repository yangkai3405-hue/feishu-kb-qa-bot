"""消息编排层：意图路由（指令 vs 知识问答 vs 岗位查询）、多轮追问、超时兜底、定时同步。"""
import datetime
import logging
import re
import threading
import time

from config import Config
from feishu.client import FeishuClient
from feishu.events import InboundMessage, start_ws, strip_mention
from kb.store import KBStore
from kb.sync import KBSyncer
from kb.local import FaqIndex, load_faq
from llm.answer import Answerer, Embedder, REFUSE_TEMPLATE, ERROR_TEMPLATE, format_reply
from feishu.cards import qa_card
from kb.feedback import record_feedback, record_unanswered
from kb.digest import build_digest, render_digest_lines, save_state
from referral.service import ReferralService

log = logging.getLogger(__name__)

SMALL_TALK_TEMPLATE = "我是内推答疑机器人 🤖 可以直接提问（如「内推奖励怎么发」），或发送 /帮助 查看指令。"
COMMAND_RE = re.compile(r"^/(帮助|help|新增内推|进度|更新进度|在招岗位|统计|同步知识库|问题清单)(\s|$)", re.IGNORECASE)
POSITION_Q_RE = re.compile(
    r"(有哪些|什么|在招|招聘中?)(岗位|职位)"
    r"|(岗位|职位).{0,4}(有|招)"
    r"|(有|找|看|想来|想问|哪些).{0,8}(岗位|职位)"
)
# 含这些词的问题是问岗位相关的制度/条件，应走 RAG 而不是查岗位列表
POSITION_EXCLUDE_RE = re.compile(r"要求|条件|资格|内推|流程")
FOLLOWUP_RE = re.compile(r"^(那|它|这个|该|还有|继续|再|上面)")
# 省略式追问：极短且以「呢」结尾（如「大专呢」「硕士呢」）。
# 不能用「len<=6」一刀切——「怎么内推」只有 4 字，却是完整独立问题，
# 会被误判为追问并把上一问拼进来，导致一次作答牵连两个问题（2026-12-08 实测）。
# 长度上限防止把「那这个制度具体是怎样的呢」这类完整问题误当追问。
ELLIPSIS_TAIL_RE = re.compile(r"呢$")
ELLIPSIS_MAX_LEN = 8
CTX_WINDOW = 300  # 追问上下文有效期（秒）
SMALLTALK_WINDOW = 86400  # 引导语防刷屏窗口（秒）


def is_followup_question(question: str) -> bool:
    """判断是否为承接上一问的追问。

    只有两类，且都必须是短句（≤ ELLIPSIS_MAX_LEN）：
      - 延续词开头（那/还有/再…），如「那硕士呢」「再具体点」；
      - 极短且以「呢」结尾的省略句，如「大专呢」「博士呢」。
    长句一律按独立问题处理（即便以「那」开头），否则「那这个制度具体是怎样的呢」
    这种完整问句会被误拼。宁可漏拼也不误拼——误拼会让模型把上一问一起答，
    比独立检索后拒答危害更大。
    """
    q = question.strip()
    if len(q) > ELLIPSIS_MAX_LEN:
        return False
    return bool(FOLLOWUP_RE.match(q)) or bool(ELLIPSIS_TAIL_RE.search(q))


class UserNameResolver:
    """open_id -> 姓名，带缓存；失败回退到 open_id 尾号。"""

    def __init__(self, client: FeishuClient):
        self.client = client
        self._cache: dict[str, str] = {}

    def name(self, open_id: str) -> str:
        if not open_id:
            return "未知用户"
        if open_id in self._cache:
            return self._cache[open_id]
        try:
            name = self.client.get_user(open_id).get("name") or f"用户{open_id[-6:]}"
        except Exception as e:
            log.warning("获取用户姓名失败 %s: %s", open_id, e)
            name = f"用户{open_id[-6:]}"
        self._cache[open_id] = name
        return name


class Bot:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.feishu = FeishuClient(cfg.app_id, cfg.app_secret)
        self.store = KBStore(cfg.data_dir / "kb_store.json")
        self.embedder = Embedder(cfg.embedding_api_key, cfg.embedding_base_url, cfg.embedding_model)
        self.answerer = Answerer(cfg.llm_api_key, cfg.llm_base_url, cfg.llm_model)
        self.syncer = KBSyncer(self.feishu, self.store, self.embedder if self.embedder.enabled else None)
        self.users = UserNameResolver(self.feishu)
        self.referral = ReferralService(self.feishu, self.cfg)
        # FAQ 直答通道（本地 qa_pairs.jsonl；未配置或目录缺失时为 None）
        self.faq = None
        if cfg.kb_local_dir and cfg.kb_local_dir.is_dir():
            faq_items = load_faq(cfg.kb_local_dir)
            if faq_items:
                self.faq = FaqIndex(faq_items)
                log.info("FAQ 直答通道已加载：%d 条", len(faq_items))
        self._last_q: dict[str, tuple[str, float]] = {}   # open_id -> (上一问, 时间)
        self._smalltalk_at: dict[str, float] = {}         # open_id -> 上次引导语时间

    # ---------- 入站处理 ----------
    def on_message(self, msg: InboundMessage):
        text = msg.text
        if msg.chat_type == "group":
            text = strip_mention(msg.text, msg.mentions)
            if not text:
                return  # 纯 @ 无内容，忽略
        text = text.strip()
        if not text:
            return
        try:
            # 指令响应快，不发占位；RAG 问答先占位提升体验
            if msg.chat_type == "group" and not COMMAND_RE.match(text):
                self.feishu.reply_text(msg.message_id, "正在查询，请稍候…")
            reply, card = self.route(text, msg)
            if reply:
                self._reply(msg, reply, card)
        except Exception as e:
            log.exception("处理消息失败")
            self.feishu.send_alert(f"消息处理异常：{e}\n来自 {msg.sender_open_id}：{text[:100]}")
            self._reply(msg, ERROR_TEMPLATE)

    def route(self, text: str, msg: InboundMessage) -> tuple[str, dict | None]:
        # 1. 斜杠指令
        if COMMAND_RE.match(text):
            if text.startswith("/同步知识库"):
                return self._admin_sync(msg), None
            if text.startswith("/问题清单"):
                return self._admin_digest(msg), None
            return self.referral.handle(text, msg.sender_open_id,
                                        self.users.name(msg.sender_open_id), msg.chat_type)

        # 2. 自然语言问岗位 -> 直接查岗位表（比 RAG 更准）
        if (self.cfg.position_table_id and POSITION_Q_RE.search(text)
                and not POSITION_EXCLUDE_RE.search(text)):
            try:
                return self.referral.handle("/在招岗位", msg.sender_open_id, "bot")
            except Exception:
                pass  # 查表失败则继续走 RAG

        # 3. 知识问答（RAG）
        return self.qa(text, msg.sender_open_id)

    # ---------- RAG ----------
    def qa(self, question: str, open_id: str) -> tuple[str, dict | None]:
        prev_q, prev_t = self._last_q.get(open_id, ("", 0.0))
        orig = question  # 用户本轮的原始问题，用于记忆（不存拼接串，避免滚雪球）
        is_followup = bool(prev_q) and (time.time() - prev_t < CTX_WINDOW) \
            and is_followup_question(question)
        if is_followup:
            question = f"{prev_q}；追问：{question}"

        # 1) FAQ 直答：命中标准问答时直接返回，不经过 LLM
        if self.faq and not is_followup:
            hit = self.faq.match(question)
            if hit:
                refs = hit.get("refs") or []
                ctx = [c for c in self.store.load() if c["doc_id"] in refs]
                self._last_q[open_id] = (orig, time.time())
                return (format_reply(hit["answer"], ctx),
                        qa_card(hit["answer"], ctx, question))

        # 2) 知识检索：先看有没有依据，再决定后续动作
        #    （短名词如「内推规则」是正经问题，必须先检索，不能当寒暄拦截）
        query_emb = None
        if self.embedder.enabled:
            try:
                query_emb = self.embedder.embed([question])[0]
            except Exception as e:
                log.warning("query 向量化失败，退化为关键词检索: %s", e)

        contexts = self.store.search(question, self.cfg.top_k, self.cfg.min_score,
                                     query_embedding=query_emb)
        if is_followup and prev_q:
            # 拼接串可能稀释关键词得分：用原问题再检索一路，取并集
            for c in self.store.search(prev_q, self.cfg.top_k, self.cfg.min_score,
                                       query_embedding=query_emb):
                if not any(x["doc_id"] == c["doc_id"] and x["text"] == c["text"] for x in contexts):
                    contexts.append(c)
            contexts = contexts[:self.cfg.top_k]

        if not contexts:
            # 无依据：短且无疑问词 → 判定为寒暄/误触，引导一次；否则明确拒答并留痕
            looks_like_chat = (len(question) < 6
                               and not any(c in question for c in "？?什么怎么如何哪些规则制度要求流程奖励"))
            if looks_like_chat:
                if time.time() - self._smalltalk_at.get(open_id, 0) < SMALLTALK_WINDOW:
                    return "", None
                self._smalltalk_at[open_id] = time.time()
                return SMALL_TALK_TEMPLATE, None
            record_unanswered(self.cfg.data_dir, question, open_id)
            return REFUSE_TEMPLATE, None

        # 3) 有依据 → LLM 受限生成
        try:
            answer, ctx = self.answerer.answer(question, contexts)
        except Exception as e:
            log.exception("LLM 调用失败")
            self.feishu.send_alert(f"LLM 调用失败：{e}")
            return ERROR_TEMPLATE, None
        if not answer:
            record_unanswered(self.cfg.data_dir, question, open_id)
            return REFUSE_TEMPLATE, None
        self._last_q[open_id] = (orig, time.time())
        return format_reply(answer, ctx), qa_card(answer, ctx, question)

    # ---------- 卡片按钮回调 ----------
    def on_card_action(self, data) -> object:
        """已解决/未解决按钮：记录反馈并弹 toast。"""
        from lark_oapi.event.callback.model.p2_card_action_trigger import (
            P2CardActionTriggerResponse, CallBackToast)
        event = data.event
        value = event.action.value or {}
        if value.get("action") != "qa_feedback":
            return None
        entry = record_feedback(
            self.cfg.data_dir, value.get("verdict", ""), value.get("q", ""),
            event.operator.open_id if event.operator else "",
            [d for d in (value.get("docs") or "").split(",") if d],
            event.context.open_chat_id if event.context else "")
        log.info("收到回答反馈: %s", entry)
        resp = P2CardActionTriggerResponse()
        resp.toast = CallBackToast()
        resp.toast.type = "success"
        resp.toast.content = ("已收到反馈，感谢！我们会持续完善知识库。"
                              if entry["verdict"] == "solved"
                              else "已记录，我们会尽快补充相关知识内容。")
        return resp

    # ---------- 知识库同步 ----------
    def do_sync(self) -> dict:
        """单一知识来源同步，阻止后一次同步覆盖前一来源索引。"""
        if self.cfg.kb_local_dir and (self.cfg.kb_doc_tokens or self.cfg.kb_wiki_space_id):
            raise ValueError("本地与云端知识源不可同时启用；使用云端时请清空 KB_LOCAL_DIR")
        stats = {"local_total": 0, "doc_updated": 0, "doc_skipped": 0, "doc_failed": 0}
        if self.cfg.kb_local_dir and self.cfg.kb_local_dir.is_dir():
            s = self.syncer.sync_local(self.cfg.kb_local_dir)
            stats["local_total"] = s["total"]
        if self.cfg.kb_doc_tokens or self.cfg.kb_wiki_space_id:
            s = self.syncer.sync(self.cfg.kb_doc_tokens, self.cfg.kb_wiki_space_id)
            stats.update(doc_updated=s["updated"], doc_skipped=s["skipped"],
                         doc_failed=s["failed"])
        # 同步后重建 FAQ（FAQ 文件可能更新）
        if self.cfg.kb_local_dir and self.cfg.kb_local_dir.is_dir():
            faq_items = load_faq(self.cfg.kb_local_dir)
            self.faq = FaqIndex(faq_items) if faq_items else None
        return stats

    # ---------- 管理指令 ----------
    def _admin_sync(self, msg: InboundMessage) -> str:
        if msg.sender_open_id not in self.cfg.admin_open_ids:
            return "仅管理员可执行知识库同步。"
        s = self.do_sync()
        return (f"✅ 知识库同步完成：\n"
                f"本地切片 {s['local_total']} 条；云文档 更新 {s['doc_updated']}"
                f" / 跳过 {s['doc_skipped']} / 失败 {s['doc_failed']}")

    def _admin_digest(self, msg: InboundMessage) -> str:
        if msg.sender_open_id not in self.cfg.admin_open_ids:
            return "仅管理员可生成问题清单。"
        if not self.cfg.digest_folder_token:
            return "未配置 DIGEST_FOLDER_TOKEN，无法生成云文档清单。"
        ok, detail = self.run_daily_digest()
        return ("✅ 问题清单已生成到云盘文件夹。\n" + detail) if ok else ("⚠️ " + detail)

    # ---------- 未解答问题自动汇总 ----------
    def run_daily_digest(self) -> tuple[bool, str]:
        """聚合新增未解答/未解决反馈 -> 在云盘文件夹生成清单文档。
        返回 (是否生成, 结果说明)。"""
        items, new_state = build_digest(self.cfg.data_dir)
        if not items:
            return False, "没有新增的未解答问题，本次不生成清单。"
        lines = render_digest_lines(items)
        now = datetime.datetime.now()
        title = f"内推机器人·未解答问题清单 {now:%Y-%m-%d}"
        doc_id = self.feishu.docx_create(self.cfg.digest_folder_token, title)
        if not doc_id:
            return False, "云文档创建失败（未返回 document_id）。"
        self.feishu.docx_append_paragraphs(doc_id, lines)
        save_state(self.cfg.data_dir, new_state)  # 写成功才推进水位线
        # 同步追加到 wiki「内推 Q&A 迭代记录」文档（问题迭代与收集；失败只告警不阻塞）
        if getattr(self.cfg, "kb_qa_doc_id", ""):
            try:
                qa_lines = []
                for it in items:
                    src = "、".join({"unanswered": "拒答", "unsolved": "点了未解决"}[s]
                                    for s in it["sources"])
                    ts = (it.get("last_ts") or "").replace("T", " ")[:16]
                    qa_lines.append(f"【待补答】{it['question']}（{src}，{it['count']} 次"
                                    + (f"，最近 {ts}" if ts else "") + "）")
                self.feishu.docx_append_paragraphs(
                    self.cfg.kb_qa_doc_id,
                    [f"== {now:%Y-%m-%d %H:%M} 自动收集 =="] + qa_lines)
                log.info("新问题已追加到 wiki Q&A 文档（%d 个）", len(items))
            except Exception as e:
                log.warning("追加 wiki Q&A 文档失败 err_type=%s", type(e).__name__)
        detail = f"《{title}》共 {len(items)} 个问题；文档 token：{doc_id}"
        log.info("问题清单已生成：%s", detail)
        return True, detail

    def start_digest_loop(self):
        """后台线程每日 DIGEST_HOUR 点生成未解答问题清单（未配置文件夹则不启动）。"""
        if not self.cfg.digest_folder_token:
            return

        def _loop():
            while True:
                now = datetime.datetime.now()
                target = now.replace(hour=self.cfg.digest_hour, minute=0, second=0,
                                     microsecond=0)
                if target <= now:
                    target += datetime.timedelta(days=1)
                time.sleep((target - now).total_seconds())
                try:
                    ok, detail = self.run_daily_digest()
                    if ok:
                        self.feishu.send_alert(f"📝 每日问题清单已生成：{detail}")
                except Exception as e:
                    log.exception("每日问题汇总失败")
                    self.feishu.send_alert(f"每日问题汇总失败：{e}")

        threading.Thread(target=_loop, daemon=True, name="kb-digest").start()
        log.info("问题清单定时任务已启动：每天 %d 点", self.cfg.digest_hour)


    # ---------- 辅助 ----------
    def _reply(self, msg: InboundMessage, text: str, card: dict | None = None):
        if card is not None:
            try:
                self.feishu.reply_card(msg.message_id, card)
                return
            except Exception as e:
                log.warning("卡片发送失败，回退纯文本: %s", e)
        try:
            self.feishu.reply_text(msg.message_id, text)
        except Exception:
            log.exception("回复失败，尝试直接私发")
            if msg.chat_type == "p2p":
                self.feishu.send_text(msg.sender_open_id, "open_id", text)

    # ---------- 定时同步 ----------
    def start_sync_loop(self):
        """后台线程定时同步知识库（daemon，随进程退出）。"""
        if self.cfg.sync_interval_hours <= 0:
            return
        interval = self.cfg.sync_interval_hours * 3600

        def _loop():
            while True:
                time.sleep(interval)
                try:
                    stats = self.do_sync()
                    log.info("定时同步完成：%s", stats)
                except Exception as e:
                    log.exception("定时同步失败")
                    self.feishu.send_alert(f"知识库定时同步失败：{e}")

        threading.Thread(target=_loop, daemon=True, name="kb-sync").start()
        log.info("定时同步已启动：每 %.1f 小时", self.cfg.sync_interval_hours)


def run(cfg: Config):
    missing = cfg.validate()
    if missing:
        log.error("缺少关键配置：%s，请在 .env 中补全", ", ".join(missing))
        raise SystemExit(1)
    bot = Bot(cfg)
    # 本地知识随镜像更新；云端首次启动也必须先建立索引。
    # 同步失败时不接收消息，避免空库进程被误认为部署成功。（准备包基线加固）
    stats = bot.do_sync()
    if not bot.store.load():
        raise SystemExit("知识库初始化失败：索引为空")
    log.info("启动知识库同步完成：%s", stats)
    bot.start_sync_loop()
    bot.start_digest_loop()
    logging.info("机器人启动（知识块数：%d）", len(bot.store.load()))
    start_ws(cfg.app_id, cfg.app_secret, bot.on_message, card_handler=bot.on_card_action)


def run_sync(cfg: Config):
    bot = Bot(cfg)
    stats = bot.do_sync()
    print(f"同步完成：{stats}")
