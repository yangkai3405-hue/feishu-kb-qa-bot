"""内推指令解析与业务逻辑（Bitable 读写）。

指令集：
  /帮助                              —— 指令清单
  /新增内推 <姓名> <岗位> [备注]      —— 新增（查重拦截）
  /进度 <姓名>                       —— 查询进度与跟进人
  /更新进度 <姓名> <新状态> [备注]    —— 更新（权限校验）
  /在招岗位                          —— 列出招聘中的岗位
"""
import datetime
import logging

from config import Config
from feishu.cards import progress_card, stats_card
from feishu.client import FeishuClient
from referral import schema as S

log = logging.getLogger(__name__)

HELP_TEXT = """我是内推答疑机器人 🤖
📌 直接 @我提问 即可查询内推制度/流程/岗位等知识（回答附文档来源）。
可用指令：
/新增内推 姓名 岗位 [备注] —— 登记一条内推
/进度 姓名 —— 查询候选人当前进度与跟进人
/更新进度 姓名 新状态 [备注] —— 更新进度（仅内推人/HR）
/在招岗位 —— 查看招聘中的岗位
/统计 —— 内推数据统计（仅管理员）
进度可选值：{}""".format(" / ".join(S.STATUS_FLOW))


class ReferralService:
    def __init__(self, client: FeishuClient, cfg: Config, get_user_name=None):
        self.client = client
        self.cfg = cfg
        self.get_user_name = get_user_name  # open_id -> 姓名（可选回调）

    # ---------- 指令入口 ----------
    def handle(self, text: str, sender_open_id: str, sender_name: str,
               chat_type: str = "p2p") -> tuple[str, dict | None]:
        """所有指令返回 (纯文本回复, 卡片或 None)；卡片发送失败时调用方回退纯文本。"""
        parts = text.split()
        cmd = parts[0]
        args = parts[1:]
        try:
            if cmd in ("/帮助", "/help", "帮助"):
                return HELP_TEXT, None
            if cmd == "/新增内推":
                return self._create(args, sender_open_id, sender_name), None
            if cmd == "/进度":
                return self._query(args, sender_open_id, chat_type)
            if cmd == "/更新进度":
                return self._update(args, sender_open_id, sender_name), None
            if cmd == "/在招岗位":
                return self._positions(), None
            if cmd == "/统计":
                return self._stats(sender_open_id)
            return f"未知指令「{cmd}」。\n{HELP_TEXT}", None
        except Exception as e:
            log.exception("内推指令执行失败")
            self.client.send_alert(f"内推指令失败：{e}\n指令：{text}")
            return "内推表暂时无法访问或本次操作未生效，请稍后重试；已通知管理员。", None

    # ---------- 新增 ----------
    def _create(self, args: list[str], sender_open_id: str, referrer_name: str) -> str:
        if len(args) < 2:
            return "格式示例：/新增内推 张三 前端开发工程师 [备注]"
        name, position = args[0], args[1]
        note = " ".join(args[2:])

        dup = self._find_record(name, position)
        if dup:
            record_id, fields = dup
            if S._plain(fields.get(S.F_STATUS)) != S.TERMINAL_BAD:
                return (f"该候选人已有在途记录，未重复创建。\n"
                        f"跟进人：{S._person(fields.get(S.F_FOLLOWER))}\n"
                        f"当前进度：{S._plain(fields.get(S.F_STATUS))}")
        # 内推人：人员字段（open_id 可用则写人员，否则退化为文本占位）
        referrer_field = [{"id": sender_open_id}] if sender_open_id else referrer_name
        fields = {
            S.F_CANDIDATE: name,
            S.F_POSITION: position,
            S.F_REFERRER: referrer_field,
            S.F_STATUS: S.STATUS_FLOW[0],
            S.F_TIME: S.now_ms(),
            S.F_HISTORY: S.append_history("", referrer_name, "", S.STATUS_FLOW[0], note),
        }
        self.client.bitable_create(self.cfg.bitable_app_token, self.cfg.bitable_table_id, fields)
        return (f"✅ 已登记内推：{name}（{position}）\n"
                f"当前进度：{S.STATUS_FLOW[0]}\n内推人：{referrer_name}\n"
                f"提示：候选人进入面试环节后请提醒 HR 填写跟进人。")

    # ---------- 查询 ----------
    def _find_record(self, name: str, position: str | None = None):
        conditions = [{"field": S.F_CANDIDATE, "value": [name]}]
        if position:
            conditions.append({"field": S.F_POSITION, "value": [position]})
        items = self.client.bitable_search(
            self.cfg.bitable_app_token, self.cfg.bitable_table_id,
            conditions=conditions, field_names=S.RECORD_FIELDS + [S.F_UPDATED_AT])
        return (items[0]["record_id"], items[0]["fields"]) if items else None

    def _query(self, args: list[str], sender_open_id: str = "",
               chat_type: str = "p2p") -> tuple[str, dict | None]:
        if not args:
            return "格式示例：/进度 张三", None
        name = args[0]
        record = self._find_record(name)
        if not record:
            # 相近姓名候选（前缀匹配，最多 3 条，脱敏）
            items = self.client.bitable_search(
                self.cfg.bitable_app_token, self.cfg.bitable_table_id,
                field_names=[S.F_CANDIDATE, S.F_POSITION, S.F_STATUS])
            near = [i for i in items
                    if name in S._plain(i["fields"].get(S.F_CANDIDATE))][:3]
            if near:
                lines = ["未精确查询到该姓名的记录，相近记录："]
                lines += [f"- {S._plain(i['fields'].get(S.F_CANDIDATE))}"
                          f"（{S._plain(i['fields'].get(S.F_POSITION))}，"
                          f"{S._plain(i['fields'].get(S.F_STATUS))}）" for i in near]
                return "\n".join(lines) + "\n如需确认请提供完整姓名。", None
            return f"未查询到「{name}」的内推记录。可用 /新增内推 登记。", None
        record_id, fields = record
        # 联系方式可见性：仅私聊且查询者为该记录内推人/跟进人/HR/管理员
        allowed = (sender_open_id in S.person_ids(fields.get(S.F_REFERRER))
                   or sender_open_id in S.person_ids(fields.get(S.F_FOLLOWER))
                   or sender_open_id in self.cfg.hr_open_ids
                   or sender_open_id in self.cfg.admin_open_ids)
        include_contact = (chat_type == "p2p" and allowed)
        if chat_type == "p2p" and not allowed:
            note = "\n（联系方式仅该记录的内推人/跟进人/HR 可见）"
        else:
            note = ""
        text = S.record_to_summary(fields, include_contact=include_contact) + note
        return text, progress_card(fields)

    # ---------- 更新 ----------
    def _update(self, args: list[str], sender_open_id: str, sender_name: str) -> str:
        if len(args) < 2:
            return ("格式示例：/更新进度 张三 一面 已约周四下午\n"
                    f"进度可选值：{' / '.join(S.STATUS_FLOW)}")
        name, new_status = args[0], args[1]
        note = " ".join(args[2:])
        if new_status not in S.STATUS_FLOW:
            return f"无效进度「{new_status}」。可选值：{' / '.join(S.STATUS_FLOW)}"
        record = self._find_record(name)
        if not record:
            return f"未查询到「{name}」的内推记录，无法更新。"
        record_id, fields = record
        referrer_ids = S.person_ids(fields.get(S.F_REFERRER))
        follower_ids = S.person_ids(fields.get(S.F_FOLLOWER))

        # 权限：仅内推人 / 跟进人 / HR / 管理员
        if (sender_open_id not in referrer_ids and sender_open_id not in follower_ids
                and sender_open_id not in self.cfg.hr_open_ids
                and sender_open_id not in self.cfg.admin_open_ids):
            return (f"仅内推人或跟进人可更新该记录进度。"
                    f"当前内推人：{S._person(fields.get(S.F_REFERRER))}，请确认身份后重试。")

        old_status = S._plain(fields.get(S.F_STATUS))
        history = S.append_history(S._plain(fields.get(S.F_HISTORY)),
                                   sender_name, old_status, new_status, note)
        self.client.bitable_update(
            self.cfg.bitable_app_token, self.cfg.bitable_table_id, record_id,
            {S.F_STATUS: new_status, S.F_HISTORY: history})
        self._notify_referrer(referrer_ids, sender_open_id, sender_name,
                              name, old_status, new_status)
        return f"✅ 进度已更新：{name} {old_status} → {new_status}\n（操作人：{sender_name}）"

    def _notify_referrer(self, referrer_ids: list[str], exclude_open_id: str,
                         sender_name: str, candidate: str, old: str, new: str):
        """进度变更后私信通知内推人（操作人本人除外；失败不影响主流程）。"""
        for open_id in referrer_ids:
            if open_id == exclude_open_id:
                continue
            try:
                self.client.send_text(
                    open_id, "open_id",
                    f"📢 内推进度更新：{candidate} {old} → {new}（操作人：{sender_name}）")
            except Exception as e:
                log.warning("私信通知内推人失败 %s: %s", open_id, e)

    # ---------- 在招岗位 ----------
    def _positions(self) -> str:
        if not self.cfg.position_table_id:
            return "未配置岗位表（BITABLE_POSITION_TABLE_ID），请管理员在 .env 中补充。"
        items = self.client.bitable_search(
            self.cfg.bitable_app_token, self.cfg.position_table_id, limit=50)
        lines = ["📋 当前招聘中的岗位："]
        count = 0
        for i in items:
            f = i["fields"]
            status = S._plain(f.get("状态"))
            if status and status != "招聘中":
                continue
            count += 1
            lines.append(f"{count}. {S._plain(f.get('岗位名称'))}"
                         f"（{S._plain(f.get('部门'))} · {S._plain(f.get('Base 地')) or '待定'}）")
        if count == 0:
            return "当前没有正在招聘的岗位。"
        return "\n".join(lines)

    # ---------- 统计（仅管理员） ----------
    def _stats(self, sender_open_id: str) -> tuple[str, dict | None]:
        if sender_open_id not in self.cfg.admin_open_ids:
            return "仅管理员可查看统计数据。", None
        items = self.client.bitable_search(
            self.cfg.bitable_app_token, self.cfg.bitable_table_id,
            field_names=[S.F_CANDIDATE, S.F_STATUS, S.F_TIME, S.F_REFERRER], limit=500)
        month = datetime.datetime.now().strftime("%Y-%m")
        month_items = [i for i in items
                       if S._plain(i["fields"].get(S.F_TIME)).startswith(month)]
        distribution = []
        for status in S.STATUS_FLOW:
            n = sum(1 for i in month_items
                    if S._plain(i["fields"].get(S.F_STATUS)) == status)
            if n:
                distribution.append((status, n))
        in_flight = sum(1 for i in month_items
                        if S._plain(i["fields"].get(S.F_STATUS)) not in (S.TERMINAL_BAD,))
        ref_counts: dict[str, int] = {}
        for i in month_items:
            name = S._person(i["fields"].get(S.F_REFERRER)).lstrip("@")
            if name and name != "未指定":
                ref_counts[name] = ref_counts.get(name, 0) + 1
        top = sorted(ref_counts.items(), key=lambda x: -x[1])[:3]
        card = stats_card(month, len(month_items), in_flight, distribution, top)
        text = (f"📊 {month} 内推统计：新增 {len(month_items)}，在途 {in_flight}。\n"
                + "\n".join(f"{s}：{n}" for s, n in distribution))
        return text, card
