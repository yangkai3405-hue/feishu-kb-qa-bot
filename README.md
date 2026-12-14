# feishu-kb-qa-bot

一个**只保留通用问答逻辑**的飞书知识库机器人参考实现：本地 / 云端知识库、RAG 有据作答、引用溯源、反馈闭环、全链路离线可测。

> 仓库不携带任何示例业务域、示例制度、示例 FAQ 或候选人数据。接入方只需要提供自己的知识源与飞书凭据。

## 核心能力

- **本地 / 云端知识源**：支持本地目录、飞书云文档、知识空间三种来源，二选一。
- **RAG 有据作答**：先检索，再生成；无证据时明确拒答，不允许模型编造。
- **引用溯源**：答案附带原文片段与来源链接，关键字段尽量逐字保留。
- **混合检索**：关键词 + 向量语义检索；未配置 Embedding 时自动退化为关键词检索。
- **反馈闭环**：拒答和“未解决”反馈会写入 JSONL，可增量聚合成“未解答问题清单”。
- **飞书长连接**：WebSocket 收消息，无需公网回调；事件幂等去重。
- **部署体检**：`doctor` 检查配置、凭据、知识源、LLM / Embedding 连通性。
- **离线测试**：不联网、不依赖真实凭据，覆盖检索、拒答、引用、反馈、健康检查等核心链路。

## 快速开始

```bash
git clone https://github.com/yangkai3405-hue/feishu-kb-qa-bot.git
cd feishu-kb-qa-bot
cp .env.example .env

# 1. 配置你自己的飞书应用与 OpenAI 兼容模型凭据
# 2. 选择一种知识源：
#    - KB_LOCAL_DIR：本地目录，含 chunks/*.md 与可选 qa_pairs.jsonl
#    - KB_DOC_TOKENS：飞书云文档 token，逗号分隔
#    - KB_WIKI_SPACE_ID：整个知识空间 ID

python main.py doctor
python main.py sync
python main.py
```

本地知识目录结构见 [docs/EXTENDING.md](docs/EXTENDING.md)。

## 离线验证

```bash
python tools/test_offline.py
```

测试入口会禁用本地 dotenv 加载并关闭 Python socket，全部用 Fake 飞书 + Fake LLM + 合成数据。

## 目录结构

```
feishu-kb-qa-bot/
├── main.py              # 入口：run / sync / doctor
├── bot.py               # 消息编排：指令、知识问答、多轮追问、反馈汇总
├── config.py            # 环境变量配置与启动前校验
├── doctor.py            # 联调体检
├── health.py            # 连接健康状态
├── healthcheck.py       # 容器探针入口
├── sdk_log.py           # SDK 日志脱敏
├── feishu/              # 飞书 REST 与 WebSocket 接入
├── kb/                  # 知识库存储、同步、本地加载、反馈、汇总
├── llm/                 # 问答与 Embedding 调用
├── examples/            # 自定义业务域 / 自定义检索示例
├── tests/               # 离线回归测试
├── tools/test_offline.py# 离线测试入口
└── docs/                # 架构、配置、部署、扩展说明
```

## 飞书开放平台配置

1. 创建**自建应用**，开通最小权限：
   - `im:message:send_as_bot`
   - 事件订阅 `im.message.receive_v1`，选择**长连接模式**
   - `contact:user.id:read`
   - 云文档只读：`docx:document:readonly`、`wiki:wiki:readonly`
2. 把机器人拉入目标群；知识来源文档 / 知识空间需把应用添加为协作者。
3. 如需卡片按钮回调，注册 `p2_card_action_trigger`。

## 适用场景

- 企业内部制度、FAQ、知识库问答
- IT 服务台、行政、HR 等需要“答案必须来自权威文档”的场景
- 需要飞书群内交互、引用溯源、可观测与可回归的团队

## 文档

- [架构与设计](docs/ARCHITECTURE.md)
- [配置参考](docs/CONFIGURATION.md)
- [部署指南](docs/DEPLOY.md)
- [扩展指南](docs/EXTENDING.md)
- [发布前检查清单](RELEASE_CHECKLIST.md)
- [贡献指南](CONTRIBUTING.md)

## 许可

[MIT](LICENSE)。请勿把真实制度、密钥、个人信息提交进仓库。
