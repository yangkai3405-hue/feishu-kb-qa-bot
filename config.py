"""统一配置：全部来自环境变量 / .env，密钥不落代码。"""
import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


def _split(v: str) -> list[str]:
    return [x.strip() for x in v.split(",") if x.strip()]


@dataclass
class Config:
    # feishu
    app_id: str = os.getenv("FEISHU_APP_ID", "")
    app_secret: str = os.getenv("FEISHU_APP_SECRET", "")

    # knowledge base
    kb_doc_tokens: list[str] = field(default_factory=lambda: _split(os.getenv("KB_DOC_TOKENS", "")))
    kb_wiki_space_id: str = os.getenv("KB_WIKI_SPACE_ID", "")
    # 本地知识库目录（chunks/*.md 一个文件一个切片 + qa_pairs.jsonl FAQ）
    kb_local_dir: Path = Path(os.getenv("KB_LOCAL_DIR", "data/kb_source")) if os.getenv("KB_LOCAL_DIR", "data/kb_source") else None

    # llm
    llm_api_key: str = os.getenv("LLM_API_KEY", "")
    llm_base_url: str = os.getenv("LLM_BASE_URL", "https://api.deepseek.com/v1")
    llm_model: str = os.getenv("LLM_MODEL", "deepseek-chat")
    # embedding 必须显式配置独立 Key/地址，不回退 LLM Key（DEV/部署约定，2026-12-04 准备包加固）
    embedding_api_key: str = os.getenv("EMBEDDING_API_KEY", "")
    embedding_model: str = os.getenv("EMBEDDING_MODEL", "")
    embedding_base_url: str = os.getenv("EMBEDDING_BASE_URL", "")

    # bitable
    bitable_app_token: str = os.getenv("BITABLE_APP_TOKEN", "")
    bitable_table_id: str = os.getenv("BITABLE_TABLE_ID", "")
    position_table_id: str = os.getenv("BITABLE_POSITION_TABLE_ID", "")

    # permissions
    admin_open_ids: set[str] = field(default_factory=lambda: set(_split(os.getenv("ADMIN_OPEN_IDS", ""))))
    hr_open_ids: set[str] = field(default_factory=lambda: set(_split(os.getenv("HR_OPEN_IDS", ""))))

    # alert
    alert_webhook: str = os.getenv("ALERT_WEBHOOK_URL", "")

    # 未解答问题自动汇总到飞书云盘文件夹（folder token；空 = 关闭）
    digest_folder_token: str = os.getenv("DIGEST_FOLDER_TOKEN", "")
    digest_hour: int = int(os.getenv("DIGEST_HOUR", "9"))  # 每天几点生成清单
    # wiki 内推 Q&A 迭代文档（doc token；每日新问题自动追加到该文档，空 = 关闭）
    kb_qa_doc_id: str = os.getenv("KB_QA_DOC_ID", "")

    # retrieval
    top_k: int = int(os.getenv("RETRIEVE_TOP_K", "5"))
    min_score: float = float(os.getenv("RETRIEVE_MIN_SCORE", "0.35"))
    data_dir: Path = Path(os.getenv("DATA_DIR", "data"))

    # 定时同步知识库（小时）；0 = 关闭
    sync_interval_hours: float = float(os.getenv("SYNC_INTERVAL_HOURS", "24"))

    def validate(self) -> list[str]:
        """返回缺失的关键配置项列表。"""
        missing = []
        if not self.app_id:
            missing.append("FEISHU_APP_ID")
        if not self.app_secret:
            missing.append("FEISHU_APP_SECRET")
        if not self.llm_api_key:
            missing.append("LLM_API_KEY")
        if not self.kb_doc_tokens and not self.kb_wiki_space_id and not self.kb_local_dir:
            missing.append("KB_DOC_TOKENS / KB_WIKI_SPACE_ID / KB_LOCAL_DIR 至少配一个")
        if not (self.bitable_app_token and self.bitable_table_id):
            missing.append("BITABLE_APP_TOKEN / BITABLE_TABLE_ID")
        # 准备包基线加固：知识源互斥、切片存在、embedding 显式配置
        if self.kb_local_dir and (self.kb_doc_tokens or self.kb_wiki_space_id):
            missing.append("本地与云端知识源不可同时启用；使用云端时请清空 KB_LOCAL_DIR")
        if self.kb_local_dir and not any((self.kb_local_dir / "chunks").glob("*.md")):
            missing.append("KB_LOCAL_DIR/chunks 下必须存在知识切片")
        if self.embedding_model and not (self.embedding_api_key and self.embedding_base_url):
            missing.append("启用 EMBEDDING_MODEL 时必须显式配置 EMBEDDING_API_KEY / EMBEDDING_BASE_URL")
        return missing


CONFIG = Config()
