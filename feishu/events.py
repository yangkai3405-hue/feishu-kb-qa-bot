"""事件接入：WebSocket 长连接 + @提及解析 + event_id 幂等去重。

仅处理 im.message.receive_v1；处理逻辑抛入线程池，避免阻塞 WS 心跳。
"""
import json
import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

import lark_oapi as lark
from lark_oapi.api.im.v1 import P2ImMessageReceiveV1
from health import ConnectionHealth

log = logging.getLogger(__name__)

DOC_TOKEN_RE = re.compile(r"(?:docx|wiki)/([A-Za-z0-9]+)")


class Deduper:
    """event_id 幂等去重（5 分钟滑动窗口，防飞书事件重复投递/重放）。"""

    def __init__(self, window: float = 300):
        self.window = window
        self._seen: dict[str, float] = {}
        self._lock = threading.Lock()

    def first_time(self, event_id: str | None) -> bool:
        if not event_id:
            return True
        now = time.time()
        with self._lock:
            for k in [k for k, t in self._seen.items() if now - t > self.window]:
                self._seen.pop(k, None)
            if event_id in self._seen:
                return False
            self._seen[event_id] = now
            return True


class InboundMessage:
    """归一化后的入站消息。"""

    def __init__(self, message_id: str, chat_type: str, chat_id: str,
                 text: str, sender_open_id: str, mentions: list[dict], event_id: str):
        self.message_id = message_id
        self.chat_type = chat_type          # "p2p" | "group"
        self.chat_id = chat_id
        self.text = text
        self.sender_open_id = sender_open_id
        self.mentions = mentions            # [{"key": "@_user_1", "open_id": ..., "name": ...}]
        self.event_id = event_id

    @property
    def mentioned_bot(self) -> bool:
        return bool(self.mentions)


def _open_id(v) -> str:
    """SDK 的 UserId 对象 / dict 兼容取 open_id。"""
    if v is None:
        return ""
    if isinstance(v, dict):
        return v.get("open_id", "") or v.get("user_id", "")
    return getattr(v, "open_id", "") or getattr(v, "user_id", "") or ""


def parse_message(event: P2ImMessageReceiveV1) -> InboundMessage | None:
    """从事件体提取归一化消息；非文本消息返回 None。"""
    msg = event.event.message
    sender = event.event.sender
    if msg.message_type != "text":
        return None
    raw: str = json.loads(msg.content).get("text", "") if msg.content else ""
    mentions = []
    for m in (msg.mentions or []):
        mentions.append({
            "key": m.key,                      # 文本中的占位符，如 @_user_1
            "open_id": _open_id(m.id),
            "name": m.name or "",
        })
    return InboundMessage(
        message_id=msg.message_id,
        chat_type=msg.chat_type,               # "p2p" / "group"
        chat_id=msg.chat_id,
        text=raw,
        sender_open_id=_open_id(sender.sender_id),
        mentions=mentions,
        event_id=getattr(getattr(event, "header", None), "event_id", "") or "",
    )


def strip_mention(text: str, mentions: list[dict]) -> str:
    """把 @机器人 占位符替换为空格，得到用户实际提问文本。"""
    out = text
    for m in mentions:
        out = out.replace(m["key"], " ")
    return re.sub(r"\s+", " ", out).strip()


def extract_doc_tokens(text: str) -> list[str]:
    """从文本中的飞书链接提取文档 token。"""
    return DOC_TOKEN_RE.findall(text)


def start_ws(app_id: str, app_secret: str, handler: Callable[[InboundMessage], None],
             card_handler: Callable | None = None, workers: int = 8):
    """启动 WebSocket 长连接并阻塞当前线程。

    card_handler: 卡片按钮点击回调 (P2CardActionTrigger) -> P2CardActionTriggerResponse
    """
    pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="msg-worker")
    deduper = Deduper()

    def on_event(data: lark.im.v1.P2ImMessageReceiveV1) -> None:
        try:
            msg = parse_message(data)
        except Exception:
            log.exception("解析事件失败")
            return
        if msg is None:
            return
        if not deduper.first_time(msg.event_id):
            log.info("重复事件，忽略: %s", msg.event_id)
            return
        pool.submit(_safe, handler, msg)

    def on_card_action(data) -> object:
        """卡片交互回调；直接在 worker 池中执行并回传响应。"""
        if card_handler is None:
            return None
        future = pool.submit(_safe_card, card_handler, data)
        try:
            return future.result(timeout=25)  # 卡片回调要求快速返回
        except Exception:
            return None

    builder = lark.EventDispatcherHandler.builder("", "") \
        .register_p2_im_message_receive_v1(on_event)
    if card_handler is not None:
        builder = builder.register_p2_card_action_trigger(on_card_action)
    event_handler = builder.build()

    import sdk_log
    sdk_log.install()
    ws = lark.ws.Client(app_id, app_secret, event_handler=event_handler,
                        log_level=lark.LogLevel.INFO)
    log.info("WebSocket 长连接启动中…")
    from lark_oapi.ws.client import loop as sdk_loop
    state = ConnectionHealth()
    state.attach(sdk_loop)
    try:
        ws.start()
    finally:
        state.close()
        pool.shutdown(wait=False, cancel_futures=True)


def _safe(handler, msg):
    try:
        handler(msg)
    except Exception:
        log.exception("处理消息失败: %s", msg.text[:100])


def _safe_card(handler, data):
    try:
        return handler(data)
    except Exception:
        log.exception("处理卡片回调失败")
        return None
