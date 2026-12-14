"""入口：
  python main.py          # 启动机器人（WebSocket 长连接）
  python main.py sync     # 手动同步知识库后退出
  python main.py doctor   # 联调自检：逐项检查配置/凭据/文档/表格/LLM 连通性
"""
import logging
import sys

from config import CONFIG
from bot import run, run_sync

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "sync":
        run_sync(CONFIG)
    elif len(sys.argv) > 1 and sys.argv[1] == "doctor":
        from doctor import run_doctor
        raise SystemExit(run_doctor(CONFIG))
    else:
        run(CONFIG)
