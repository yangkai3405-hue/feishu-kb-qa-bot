"""示例：如何新增一个自定义业务指令域。

把它接到 bot.py 很容易：
  1. 在本文件实现 handle(text, sender_open_id, sender_name, chat_type) -> (text, card|None)
  2. 在 bot.py 的 route() 里用你的指令前缀分发过来
  3. 用 Fake 客户端在 tests/ 加离线用例（参照 tests/test_core.py 的 _svc()）

本示例不访问网络，可直接运行（python examples/custom_domain.py）。
"""
from __future__ import annotations


class CustomDomain:
    """最小业务域骨架：一个内存待办表，演示指令解析与回复组装。"""

    def __init__(self):
        self._items: list[str] = []

    def handle(self, text: str, sender_open_id: str, sender_name: str,
               chat_type: str = "p2p") -> tuple[str, dict | None]:
        parts = text.split()
        cmd = parts[0] if parts else ""
        args = parts[1:]

        if cmd in ("/帮助", "/help"):
            return ("/待办 内容 —— 新增\n/列表 —— 查看\n/清空 —— 清空"
                    "（仅演示，真实业务请接你自己的存储系统并做权限校验）", None)

        if cmd == "/待办":
            if not args:
                return "用法：/待办 内容", None
            self._items.append(" ".join(args))
            return f"✅ 已记录（共 {len(self._items)} 条）", None

        if cmd == "/列表":
            if not self._items:
                return "暂无待办。", None
            return "\n".join(f"{i}. {t}" for i, t in enumerate(self._items, 1)), None

        if cmd == "/清空":
            self._items.clear()
            return "已清空。", None

        return f"未知指令「{cmd}」。发送 /帮助 查看。", None


if __name__ == "__main__":
    domain = CustomDomain()
    print(domain.handle("/待办 买牛奶", "ou_demo", "演示用户")[0])
    print(domain.handle("/列表", "ou_demo", "演示用户")[0])
