# feishu-kb-qa-bot

> 一个生产级、防编造的**飞书知识库问答机器人参考实现**：本地 / 云端知识库 + RAG 有据作答 + 引用溯源，附带可替换的示例业务指令层，全链路离线可测。

[![tests](https://img.shields.io/badge/tests-47%20passed-brightgreen)](#离线验证)
[![python](https://img.shields.io/badge/python-3.12%2B-blue)](https://www.python.org/)
[![license](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

---

## 为什么做这个项目

给飞书群加一个"能查资料、不乱编"的问答机器人，看起来只是接个 LLM，真正落地会踩一堆坑：

- 模型一本正经编制度、编金额 → 需要**检索把关 + 强制引用 + 无据拒答**两道闸；
- 中文口语问法和制度用词对不上（"大专" vs "统招本科"）→ 需要**同义词桥接**；
- 飞书事件重复投递 → 需要**幂等去重**；
- 知识文档天天变 → 需要**增量同步且不丢旧知识**；
- 改一行代码就担心线上炸 → 需要**不联网、不依赖真实凭据的回归测试**和**部署前体检**。

本项目把这些踩过的坑固化成一套**可直接运行、可整体替换业务层**的参考实现。核心引擎与业务解耦：问答能力是通用的，随仓库附带的"内推"业务只是一个演示如何读写多维表格、做权限校验、发消息卡片的**示例域**。

> ⚠️ 仓库内所有制度条款、金额、链接、人员标识均为**虚构演示数据**，与任何真实公司无关。正式使用前请按 [发布前检查清单](RELEASE_CHECKLIST.md) 完成替换与脱敏。

## 它能做什么

**核心问答能力（通用引擎）**

- **有据作答、无据拒答**：检索得分不足不调用 LLM；即使调用，System Prompt 强制只依据资料、逐字照抄关键字段、标注来源编号，依据不足输出 `NO_EVIDENCE` 走统一拒答话术。
- **混合检索**：中文 2-gram + 关键词得分（0.4）与向量余弦相似度（0.6）加权融合；未配置 Embedding 时自动退化为纯关键词检索。
- **引用溯源**：回答末尾附来源（文档标题 · 章节 · 条款，或可点击链接），同文档多切片去重。
- **FAQ 直答**：高频标准问答命中后直接返回，不经过 LLM，更快更稳；阈值收紧到 0.75，宁可不答也不误答。
- **口语桥接**：内置同义词扩展（内推↔内部推荐、多少↔金额/标准、大专↔统招本科…）与疑问句停用词过滤，弥合口语与制度用词的鸿沟。
- **多轮追问**：5 分钟内的短追问自动拼接上文；采用"宁可漏拼不误拼"判定（长度 ≤ 8 且延续词开头或"呢"结尾），避免把两个独立问题答成一锅粥；并做原问题 + 拼接串双路检索取并集。
- **防刷屏**：无依据的极短寒暄每天只引导一次。

**接入与运维**

- **飞书长连接**：WebSocket 长连接收消息，无需公网回调；线程池处理，不阻塞心跳；`event_id` 5 分钟滑动窗口幂等去重。
- **消息卡片**：问答卡片带可点击来源与"已解决 / 未解决"反馈按钮，发送失败自动回退纯文本。
- **反馈闭环**：拒答与"未解决"反馈写入 JSONL，按水位线增量聚合，每日自动生成"未解答问题清单"云文档，驱动知识库补全。
- **知识库同步**：本地目录 / 云文档 / 知识空间三选一；云文档按 `revision_id` 增量同步，未变更文档复用旧向量，同步失败保留旧分块不丢知识。
- **联调体检**：`python main.py doctor` 逐项检查配置、飞书凭据、文档可读性、表格字段类型、LLM / Embedding 连通性，拿到凭据跑一次就知道差什么。

**示例业务层（可替换 / 可删除）**

随仓库附带一个"内推答疑"示例域，演示如何把领域指令接到问答引擎之上：`/新增内推`、`/进度`、`/更新进度`、`/在招岗位`、`/统计`。包含**多维表格读写、候选人联系方式按权限脱敏、进度状态机、变更私信通知**。不需要它的话，删掉 `referral/` 与 `bot.py` 中对应路由即可，核心问答不受影响。

## 快速开始

需要 Python 3.12+。

```bash
# 1. 建虚拟环境
python3.12 -m venv .venv && source .venv/bin/activate

# 2. 安装依赖（锁文件带哈希，可复现）
pip install --require-hashes -r requirements.lock
pip install -r requirements-dev.txt

# 3. 配置（仓库自带虚构示例知识库，可先不填真实凭据体验离线测试）
cp .env.example .env
# 填写自己的飞书应用与 OpenAI 兼容模型凭据

# 4. 联调体检 → 同步知识库 → 启动
python main.py doctor
python main.py sync
python main.py
```

Docker 部署见 [docs/DEPLOY.md](docs/DEPLOY.md)：非 root（UID/GID 10001）、只读根文件系统、依赖哈希锁定。

## 离线验证

无需任何密钥、不联网、不使用真实数据：

```bash
python tools/test_offline.py
```

测试入口会禁用本地 dotenv 加载并关闭 Python socket，全部用 Fake 飞书 + Fake LLM + 合成数据，覆盖：分块、混合检索与相对过滤、同义词桥接、引用去重、幂等、追问判定、FAQ 直答、增量同步、拒答、卡片与反馈、权限脱敏、健康检查等 **47 项**。

## 目录结构

```
feishu-kb-qa-bot/
├── main.py              # 入口：run（启动）/ sync（同步知识库）/ doctor（联调体检）
├── bot.py               # 编排层：意图路由（指令 / RAG / 岗位查询）、多轮追问、定时同步
├── config.py            # 环境变量配置与启动前校验
├── doctor.py            # 联调体检：配置/凭据/文档/表格/模型 逐项检查
├── health.py            # 基于 SDK 连接日志与心跳的本地就绪探针（不落敏感信息）
├── healthcheck.py       # 供容器探针调用的只读就绪命令
├── sdk_log.py           # 过滤 SDK 日志中的连接 URL / payload / 异常
├── feishu/
│   ├── client.py        # REST 客户端：tenant_access_token 管理、im/docx/wiki/bitable
│   └── events.py        # WebSocket 长连接、@解析、event_id 幂等去重、卡片回调
├── kb/
│   ├── store.py         # 本地 JSON 存储 + 混合检索（关键词 0.4 + 向量 0.6）
│   ├── local.py         # 本地切片（front-matter）与 FAQ 加载、FAQ 直答索引
│   ├── sync.py          # 文档同步：wiki 解析、分块、按 revision_id 增量对比
│   ├── feedback.py      # 反馈 / 未答问题 JSONL 留痕
│   └── digest.py        # 未解答问题增量聚合与清单渲染
├── llm/
│   └── answer.py        # Embedding + 带引用的受限生成（NO_EVIDENCE 拒答）+ 话术模板
├── referral/            # 【示例业务层，可替换/删除】内推指令与多维表格
│   ├── schema.py        # 字段映射、状态机、脱敏格式化
│   └── service.py       # /新增内推 /进度 /更新进度 /在招岗位 /统计
├── data/kb_source/      # 【虚构演示数据】chunks/*.md + qa_pairs.jsonl
├── examples/            # 扩展示例：自定义业务域 / 自定义检索
├── tests/               # 离线回归（Fake 客户端，无需密钥）
├── tools/test_offline.py# 离线测试入口（禁网、假凭据）
├── docs/                # 架构、配置、部署、扩展指南
├── .env.example         # 配置模板
├── requirements.lock    # 带哈希的运行依赖锁
└── RELEASE_CHECKLIST.md # 发布前检查清单（含脱敏项）
```

## 飞书开放平台配置

1. 创建**自建应用**，开通最小权限：
   - `im:message:send_as_bot`（发消息）
   - 事件订阅 `im.message.receive_v1`，选择**长连接模式**（无需公网回调）
   - `contact:user.id:read`
   - 云文档只读：`docx:document:readonly`、`wiki:wiki:readonly`
   - 如使用示例业务：`bitable:app`
2. 事件订阅添加 `im.message.receive_v1`；如需卡片按钮回调，注册 `p2_card_action_trigger`。
3. 把机器人拉入目标群；知识来源文档 / 知识空间需**手动把应用添加为协作者（可阅读）**。

多维表格建表字段见 [docs/EXTENDING.md](docs/EXTENDING.md)（示例业务部分）。

## 适用场景与边界

**适合**：企业内部制度 / FAQ / 知识库问答，HR、IT 服务台、行政等"答案必须来自权威文档、不能编"的场景；需要飞书群内交互、引用溯源、可观测与可回归的团队。

**不适合**：开放式闲聊 / 创作；需要跨文档复杂推理但资料本身不完整的场景；对延迟极敏感且不能接受检索+生成两段式调用的场景。

## 文档

- [架构与设计决策](docs/ARCHITECTURE.md) —— 分层、防编造双闸、检索调优、对抗式审查记录
- [配置参考](docs/CONFIGURATION.md) —— 全部环境变量说明
- [部署指南](docs/DEPLOY.md) —— Docker / 生产加固
- [扩展与替换业务层](docs/EXTENDING.md) —— 换成你自己的知识库与业务指令
- [发布前检查清单](RELEASE_CHECKLIST.md) —— 脱敏、合规、上线前逐项确认
- [贡献指南](CONTRIBUTING.md)

## 许可

[MIT](LICENSE)。仓库内示例数据均为虚构，项目代码按 MIT 提供；请勿将真实制度、简历、密钥提交进来。
