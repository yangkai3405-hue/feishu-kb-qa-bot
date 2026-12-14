# 配置参考

所有配置来自环境变量，`config.py` 读取 `.env`（本地）或平台注入的环境变量（生产）。`python main.py doctor` 可逐项验证。

## 飞书

| 变量 | 必填 | 说明 |
|---|---|---|
| `FEISHU_APP_ID` | 是 | 自建应用 App ID |
| `FEISHU_APP_SECRET` | 是 | 自建应用 App Secret |

## 知识库来源（三选一，互斥）

| 变量 | 说明 |
|---|---|
| `KB_LOCAL_DIR` | 本地目录，含 `chunks/*.md` 与可选 `qa_pairs.jsonl` |
| `KB_DOC_TOKENS` | 逗号分隔的 docx / wiki token 或链接 |
| `KB_WIKI_SPACE_ID` | 整个 wiki 空间 ID |

同时配置本地与云端会被 `validate()` 判为错误并拒绝启动。

## LLM 与 Embedding

| 变量 | 默认值 | 说明 |
|---|---|---|
| `LLM_API_KEY` | 空（必填） | OpenAI 兼容接口 Key |
| `LLM_BASE_URL` | `https://api.deepseek.com/v1` | chat/completions 端点前缀 |
| `LLM_MODEL` | `deepseek-chat` | 模型名 |
| `EMBEDDING_API_KEY` | 空 | 独立 Key，不与 LLM 混用 |
| `EMBEDDING_BASE_URL` | 空 | /embeddings 端点前缀 |
| `EMBEDDING_MODEL` | 空 | 为空则退化为纯关键词检索 |

## 权限

| 变量 | 说明 |
|---|---|
| `ADMIN_OPEN_IDS` | 逗号分隔，可执行 `/同步知识库`、`/问题清单` |

## 未解答问题汇总

| 变量 | 默认值 | 说明 |
|---|---|---|
| `DIGEST_FOLDER_TOKEN` | 空 | 云盘文件夹 token，用于生成问题清单 |
| `DIGEST_HOUR` | `9` | 每天几点生成 |
| `QA_DOC_ID` | 空 | 可选，未解答问题追加到的文档 token |

## 检索与同步

| 变量 | 默认值 | 说明 |
|---|---|---|
| `RETRIEVE_TOP_K` | `5` | 每次检索返回片段数 |
| `RETRIEVE_MIN_SCORE` | `0.35` | 最低检索得分 |
| `SYNC_INTERVAL_HOURS` | `24` | 定时同步间隔，`0` 关闭 |
| `DATA_DIR` | `data` | 索引与运行态数据目录 |
| `ALERT_WEBHOOK_URL` | 空 | 可选告警 webhook |
