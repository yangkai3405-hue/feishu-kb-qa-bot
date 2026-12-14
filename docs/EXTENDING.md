# 扩展：换成你自己的知识库与业务

## 一、换成你自己的知识库

三种来源，任选其一（互斥）：

### 方式 A：本地目录（推荐起步）

1. 清空 `data/kb_source/chunks/`，放入你的 `.md` 切片，一个文件一个切片：

   ```markdown
   ---
   id: KB-001
   title: 报销制度
   chapter: 财务
   article: 第三条
   keywords: [报销, 差旅, 发票]
   ---
   正文内容……
   ```

2. 重写 `qa_pairs.jsonl`（可留空）：每行 `{"id","question","answer","refs"}`。
3. 保持 `KB_LOCAL_DIR=data/kb_source`，确保 `KB_DOC_TOKENS`、`KB_WIKI_SPACE_ID` 为空。
4. 运行 `python main.py doctor` → `python main.py sync`。

### 方式 B：飞书云文档

- 把来源文档的 token 或链接填进 `KB_DOC_TOKENS`（逗号分隔），清空 `KB_LOCAL_DIR`。
- 应用需对这些文档有**阅读权限**（手动加为协作者）。
- 同步按 `revision_id` 增量：未变更文档复用旧向量；同步失败保留旧分块。

### 方式 C：整个知识空间

- 填 `KB_WIKI_SPACE_ID`，清空 `KB_LOCAL_DIR`，应用需对该空间有阅读权限。

## 二、替换示例业务层

随仓库的 `referral/` 是"如何把领域指令接到引擎上"的完整示例。四条替换路径：

### 路径 1：只要知识问答，不要任何业务指令

1. 删除 `referral/` 目录。
2. 在 `bot.py` 中删除 `ReferralService` 的实例化、`route()` 里的指令分支与岗位查询分支，以及 `doctor.py` 中对 `referral.schema` 的引用。
3. 核心 RAG 路径不依赖 `referral/`，问答照常工作。

### 路径 2：改成你自己的业务指令

参照 `referral/service.py` 的 `handle(text, sender, name, chat_type) -> (text, card)` 接口：

- 在 `config.py` 增加你的配置字段；
- 新建 `your_domain/` 实现 `handle()`；
- 在 `bot.py` 的 `route()` 里注册你的指令前缀；
- 在 `tests/` 增加 Fake 客户端的离线用例。

### 路径 3：换检索后端

若语料规模大、需要更强的语义检索，替换 `kb/store.py` 的 `KBStore.search()`：保持入参 `(query, top_k, min_score, query_embedding)` 与返回 `list[dict]`（含 `doc_id/title/text/score`）不变，其余模块无需改动。可接入 FAISS / 向量数据库 / 商用检索服务。

### 路径 4：换 LLM / Embedding

两者都是 OpenAI 兼容接口，改 `.env` 的 `LLM_BASE_URL` / `LLM_MODEL` / `EMBEDDING_*` 即可。非兼容接口需在 `llm/answer.py` 改造 `Answerer.answer()` 与 `Embedder.embed()`，并保持返回签名。

## 三、扩展示例

`examples/` 提供：

- `custom_domain.py`：一个最小自定义业务域骨架；
- `custom_retriever.py`：替换检索后端的接口示例。

它们只依赖核心模块，可直接复制到你的项目里改。

## 四、配置校验速查

`config.py` 的 `validate()` 会拦截：知识源未配置、本地与云端同时配置、本地切片目录为空、启用 Embedding 但未给 Key/URL、缺少飞书 / LLM 必填项。`doctor` 在此基础上再验证外部连通性。
