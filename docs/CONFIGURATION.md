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
| `KB_LOCAL_DIR` | 本地目录，默认 `data/kb_source`。含 `chunks/*.md` 与 `qa_pairs.jsonl` |
| `KB_DOC_TOKENS` | 逗号分隔的 docx/wiki token 或链接；配置时须清空 `KB_LOCAL_DIR` |
| `KB_WIKI_SPACE_ID` | 整个 wiki 空间 ID；配置时须清空 `KB_LOCAL_DIR` |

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

启用 `EMBEDDING_MODEL` 时必须同时提供 Key 与 Base URL，否则校验失败。

## 示例业务（可选，多维表格）

| 变量 | 说明 |
|---|---|
| `BITABLE_APP_TOKEN` | 多维表格 app token |
| `BITABLE_TABLE_ID` | 主表 table id |
| `BITABLE_POSITION_TABLE_ID` | 岗位辅表 id（`/在招岗位` 用） |

## 权限

| 变量 | 说明 |
|---|---|
| `ADMIN_OPEN_IDS` | 逗号分隔，可执行 `/同步知识库`、`/问题清单` |
| `HR_OPEN_IDS` | 逗号分隔，可更新任意记录进度（示例业务） |

## 未解答问题汇总

| 变量 | 默认值 | 说明 |
|---|---|---|
| `DIGEST_FOLDER_TOKEN` | 空 | 云盘文件夹 token；为空则不启动每日汇总 |
| `DIGEST_HOUR` | `9` | 每天几点生成清单 |
| `KB_QA_DOC_ID` | 空 | 可选：新问题的同时追加到此 wiki 文档 |

## 告警

| 变量 | 说明 |
|---|---|
| `ALERT_WEBHOOK_URL` | 飞书群自定义机器人 webhook；留空则错误只写日志 |

## 检索与运行

| 变量 | 默认值 | 说明 |
|---|---|---|
| `RETRIEVE_TOP_K` | `5` | 每次检索喂给模型的最大片段数 |
| `RETRIEVE_MIN_SCORE` | `0.24` | 保召回阈值；精确把关交给 LLM 的 NO_EVIDENCE |
| `DATA_DIR` | `data` | 运行态数据目录（索引、反馈、水位线） |
| `SYNC_INTERVAL_HOURS` | `24` | 定时同步间隔，0 关闭 |
| `HEALTH_STATE_PATH` | `/tmp/kb-qa-bot-health.json` | 本地就绪状态文件 |

## 调参建议

- 出现"有据却拒答"：先查知识库是否真的覆盖该问题；再适当**降低** `RETRIEVE_MIN_SCORE`，但用回归测试确认不引入无据乱答。
- 出现"无据却乱答"：提高 `RETRIEVE_MIN_SCORE`，并检查 System Prompt 的照抄与 NO_EVIDENCE 约束是否被改动。
- 召回噪声大：调低 `top_k` 或收紧 `SYNONYMS`（`kb/store.py`）。
