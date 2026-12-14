# 示例知识库（虚构数据）

本目录是**完全虚构的演示数据**，仅用于展示本项目的知识库格式与检索效果，
与任何真实公司、制度或个人无关。请在正式使用时整体替换为你自己的内容。

## 目录约定

```
kb_source/
├── chunks/           每个 .md 文件是一个检索切片
│   └── KB-015-渠道入口.md
└── qa_pairs.jsonl     每行一条标准问答（高置信直答，不经过 LLM）
```

## 切片格式

每个切片以 YAML front-matter 声明元数据，`---` 之间为正文：

```markdown
---
id: KB-015
title: 内推渠道入口
chapter: 内部推荐
article: 渠道
keywords: [内推渠道, 内推入口, 投递简历]
url: https://example.invalid/referral-form
---

正文字节。一个文件一个切片，不做二次切分。
```

- `id`：切片唯一标识，FAQ 的 `refs` 用它引用本切片。
- `title` / `chapter` / `article`：出处元信息，回答时用于生成引用标注。
- `keywords`：补充检索词，与正文一起进入关键词索引。
- `url`（可选）：引用来源渲染为可点击链接。

## FAQ 格式

`qa_pairs.jsonl` 每行一条 JSON：

```json
{"id": "QA-001", "question": "示例问题？", "answer": "示例答案。", "refs": ["KB-015"]}
```

命中 FAQ 时直接返回标准答案（带引用），不调用 LLM——比 RAG 更快也更稳定。
FAQ 判断阈值为 `FaqIndex.match(..., min_score=0.75)`，宁可不答也不误答。

## 如何换成你自己的知识库

1. 删除 `chunks/` 下所有示例 `.md`，放入你的切片（一个主题一个文件）。
2. 重写 `qa_pairs.jsonl`（可留空文件，程序会跳过）。
3. 或通过环境变量 `KB_DOC_TOKENS` / `KB_WIKI_SPACE_ID` 改为从飞书云文档同步（见根 README）。

> 注意：`data/` 下的运行态文件（反馈、未答问题、索引、水位线）都在 `.gitignore` 中，
> 只有 `data/kb_source/` 会入库。
