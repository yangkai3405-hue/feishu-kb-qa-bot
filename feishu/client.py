"""飞书 OpenAPI HTTP 客户端（tenant_access_token 自动管理）。

设计取舍：事件订阅（WebSocket 长连接）用官方 lark-oapi SDK（见 events.py）；
REST 调用统一走本模块的直接 HTTP 封装——请求/响应结构完全可控，便于排错与测试。
"""
import json
import time
import logging

import requests

log = logging.getLogger(__name__)

OPEN_API = "https://open.feishu.cn/open-apis"


class FeishuApiError(Exception):
    def __init__(self, api: str, code, msg: str):
        self.api, self.code, self.msg = api, code, msg
        super().__init__(f"[{api}] code={code} msg={msg}")


class FeishuClient:
    def __init__(self, app_id: str, app_secret: str):
        self.app_id = app_id
        self.app_secret = app_secret
        self._token: str | None = None
        self._token_expire_at: float = 0

    # ---------- auth ----------
    def tenant_access_token(self) -> str:
        if self._token and time.time() < self._token_expire_at - 300:
            return self._token
        resp = requests.post(
            f"{OPEN_API}/auth/v3/tenant_access_token/internal",
            json={"app_id": self.app_id, "app_secret": self.app_secret},
            timeout=10,
        )
        data = resp.json()
        if data.get("code") != 0:
            raise FeishuApiError("tenant_access_token", data.get("code"), data.get("msg", ""))
        self._token = data["tenant_access_token"]
        self._token_expire_at = time.time() + data.get("expire", 7200)
        return self._token

    # ---------- base request ----------
    def _request(self, method: str, path: str, *, params=None, body=None, base=OPEN_API) -> dict:
        url = f"{base}{path}"
        headers = {"Authorization": f"Bearer {self.tenant_access_token()}"}
        resp = requests.request(
            method, url, params=params, json=body, headers=headers, timeout=30
        )
        if resp.status_code != 200:
            raise FeishuApiError(path, resp.status_code, resp.text[:500])
        data = resp.json()
        # tenant_access_token 接口无 code 字段；业务接口 code != 0 视为失败
        if "code" in data and data.get("code") != 0:
            raise FeishuApiError(path, data.get("code"), data.get("msg", ""))
        return data

    # ---------- im ----------
    def send_text(self, receive_id: str, receive_id_type: str, text: str) -> dict:
        """主动发送文本消息（私聊场景 / 私信通知）。"""
        return self._request(
            "POST", "/im/v1/messages",
            params={"receive_id_type": receive_id_type},
            body={"receive_id": receive_id, "msg_type": "text",
                  "content": json.dumps({"text": text})},
        )

    def reply_text(self, message_id: str, text: str) -> dict:
        """回复指定消息（群聊场景，引用原消息避免刷屏错位）。"""
        return self._request(
            "POST", f"/im/v1/messages/{message_id}/reply",
            body={"msg_type": "text", "content": json.dumps({"text": text})},
        )

    def reply_card(self, message_id: str, card: dict) -> dict:
        """回复消息卡片（msg_type=interactive）。"""
        return self._request(
            "POST", f"/im/v1/messages/{message_id}/reply",
            body={"msg_type": "interactive", "content": json.dumps(card)},
        )

    # ---------- docx / wiki ----------
    def docx_raw_content(self, document_id: str) -> str:
        data = self._request(
            "GET", f"/docx/v1/documents/{document_id}/raw_content",
            params={"lang": 1},  # 1=中文；该接口 lang 仅接受 0/1/2 数字枚举
        )
        return data.get("data", {}).get("content", "")

    def docx_meta(self, document_id: str) -> dict:
        data = self._request("GET", f"/docx/v1/documents/{document_id}", params={})
        doc = data.get("data", {}).get("document", {})
        return {"title": doc.get("title", document_id), "revision_id": doc.get("revision_id")}

    def docx_create(self, folder_token: str, title: str) -> str:
        """在指定云空间文件夹新建飞书文档，返回 document_id。"""
        data = self._request(
            "POST", "/docx/v1/documents",
            body={"folder_token": folder_token, "title": title},
        )
        return data.get("data", {}).get("document", {}).get("document_id", "")

    def docx_append_paragraphs(self, document_id: str, lines: list[str]) -> int:
        """向文档末尾批量追加文本段落（每行一段），返回成功写入的段落数。

        docx 单次最多 50 个子块，超长自动分批。"""
        written = 0
        for i in range(0, len(lines), 50):
            batch = lines[i:i + 50]
            self._request(
                "POST", f"/docx/v1/documents/{document_id}/blocks/{document_id}/children",
                body={
                    "children": [
                        {"block_type": 2, "text": {
                            "elements": [{"text_run": {"content": ln}}],
                            "style": {}}}
                        for ln in batch
                    ],
                    "index": -1,
                    "document_revision_id": -1,
                },
            )
            written += len(batch)
        return written

    def wiki_get_node(self, token: str) -> dict:
        """wiki token -> 实际文档 obj_token / obj_type / 标题。"""
        data = self._request(
            "GET", "/wiki/v2/spaces/get_node",
            params={"token": token, "obj_type": "wiki"},
        )
        return data.get("data", {}).get("node", {})

    def wiki_list_space_nodes(self, space_id: str) -> list[dict]:
        """遍历知识空间全部节点（分页）。"""
        nodes, page_token = [], ""
        while True:
            params = {"space_id": space_id, "page_size": 50}
            if page_token:
                params["page_token"] = page_token
            data = self._request("GET", "/wiki/v2/spaces/nodes", params=params)
            page = data.get("data", {})
            nodes.extend(page.get("items", []))
            page_token = page.get("page_token") or ""
            if not page.get("has_more") or not page_token:
                return nodes

    # ---------- contact ----------
    def get_user(self, open_id: str) -> dict:
        """open_id -> 用户信息（name 等）。"""
        data = self._request(
            "GET", f"/contact/v3/users/{open_id}",
            params={"user_id_type": "open_id"},
        )
        return data.get("data", {}).get("user", {}) or {}

    # ---------- 通用多维表格接口（可选业务扩展） ----------
    def bitable_list_fields(self, app_token: str, table_id: str) -> list[dict]:
        """列出表格全部字段（name/type），用于 doctor 体检。"""
        data = self._request(
            "GET", f"/bitable/v1/apps/{app_token}/tables/{table_id}/fields",
            params={"page_size": 100},
        )
        return data.get("data", {}).get("items", []) or []

    def bitable_search(self, app_token: str, table_id: str, conditions: list[dict] | None = None,
                       field_names: list[str] | None = None, limit: int = 20) -> list[dict]:
        """按条件检索记录（自动翻页直至取完或达到 limit）。
        conditions: [{"field": 字段名, "operator": "is", "value": [..]}]"""
        body: dict = {"automatic_fields": False, "page_size": min(limit, 500)}
        if field_names:
            body["field_names"] = field_names
        if conditions:
            body["filter"] = {"conjunction": "and", "conditions": [
                {"field_name": c["field"], "operator": c.get("operator", "is"), "value": c["value"]}
                for c in conditions
            ]}
        items, page_token = [], ""
        while True:
            if page_token:
                body["page_token"] = page_token
            data = self._request(
                "POST", f"/bitable/v1/apps/{app_token}/tables/{table_id}/records/search",
                body=body,
            )
            page = data.get("data", {})
            items.extend(page.get("items", []) or [])
            page_token = page.get("page_token") or ""
            if not page.get("has_more") or not page_token or len(items) >= limit:
                return items[:limit]

    def bitable_create(self, app_token: str, table_id: str, fields: dict) -> dict:
        data = self._request(
            "POST", f"/bitable/v1/apps/{app_token}/tables/{table_id}/records",
            body={"fields": fields},
        )
        return data.get("data", {}).get("record", {})

    def bitable_update(self, app_token: str, table_id: str, record_id: str, fields: dict) -> dict:
        data = self._request(
            "PUT", f"/bitable/v1/apps/{app_token}/tables/{table_id}/records/{record_id}",
            body={"fields": fields},
        )
        return data.get("data", {}).get("record", {})

    def bitable_delete(self, app_token: str, table_id: str, record_id: str) -> dict:
        data = self._request(
            "DELETE", f"/bitable/v1/apps/{app_token}/tables/{table_id}/records/{record_id}",
        )
        return data.get("data", {})

    # ---------- alert ----------
    def send_alert(self, text: str):
        """告警到飞书群自定义机器人 webhook；未配置则仅打日志。"""
        log.warning("[ALERT] %s", text)
        from config import CONFIG
        if not CONFIG.alert_webhook:
            return
        try:
            requests.post(CONFIG.alert_webhook, json={"msg_type": "text",
                                                      "content": {"text": text}}, timeout=10)
        except Exception as e:  # 告警本身失败不能再抛
            log.error("发送告警失败: %s", e)
