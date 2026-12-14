# 扩展指南

## 一、接入你自己的知识库

三种来源，任选其一（互斥）。

### 方式 A：本地目录

目录结构：

```
your-kb/
├── chunks/
│   ├── KB-001.md
│   └── KB-002.md
└── qa_pairs.jsonl   # 可选
```

每个 `chunks/*.md` 一个切片，可带 front-matter：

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

`qa_pairs.jsonl` 每行：

```json
{"id":"Q1","question":"...","answer":"...","refs":["KB-001"]}
```

配置：

```bash
KB_LOCAL_DIR=/path/to/your-kb
KB_DOC_TOKENS=
KB_WIKI_SPACE_ID=
```

然后执行：

```bash
python main.py doctor
python main.py sync
```

### 方式 B：飞书云文档

- 把文档 token 或链接填进 `KB_DOC_TOKENS`（逗号分隔）。
- 应用需对文档有阅读权限。
- 同步按 `revision_id` 增量，未变更文档复用旧向量。

### 方式 C：知识空间

- 填 `KB_WIKI_SPACE_ID`。
- 应用需对该空间有阅读权限。

## 二、新增自定义业务域

如果你想在知识问答之外增加自己的指令，可以参考 `examples/custom_domain.py`：

1. 实现 `handle(text, sender_open_id, sender_name, chat_type) -> (text, card|None)`。
2. 在 `bot.py` 的 `route()` 里注册你的指令前缀。
3. 在 `tests/` 增加 Fake 客户端的离线用例。

## 三、替换检索后端

语料规模大或需要更强语义检索时，替换 `kb/store.py` 的 `KBStore.search()`：

- 保持入参：`(query, top_k, min_score, query_embedding)`
- 保持返回：`list[dict]`，至少包含 `doc_id / title / text / score`
- 其他模块无需改动

可接入 FAISS、向量数据库或商用检索服务。

## 四、替换 LLM / Embedding

两者都是 OpenAI 兼容接口，改 `.env` 的 `LLM_BASE_URL / LLM_MODEL / EMBEDDING_*` 即可。非兼容接口需改造 `llm/answer.py` 的 `Answerer.answer()` 与 `Embedder.embed()`，保持返回签名不变。
