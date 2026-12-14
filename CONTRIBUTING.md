# 贡献指南

感谢你考虑改进这个项目。为了让核心引擎保持稳定、可回归，请遵守以下约定。

## 行为准则

参与即表示同意 [Code of Conduct](CODE_OF_CONDUCT.md)。

## 开始之前

- 提 Issue 讨论大改动，避免白做。
- 安全漏洞**不要**公开提 Issue，见 [SECURITY.md](SECURITY.md)。

## 开发环境

```bash
python3.12 -m venv .venv && source .venv/bin/activate
pip install --require-hashes -r requirements.lock
pip install -r requirements-dev.txt
cp .env.example .env   # 个人凭据只放本地 .env，永不提交
```

## 硬性规则

1. **测试必须离线**：任何测试都不得访问真实飞书 / 模型接口。用 Fake 客户端 + 合成数据，沿用 `tests/` 与 `tools/test_offline.py` 的模式（测试入口已关闭 socket）。
2. **不得提交敏感信息**：真实密钥、open_id、飞书 token、个人信息、内部制度原文一律不进 Git。测试只使用内联合成数据。
3. **防编造优先**：任何改动不得削弱"无据拒答、强制引用、关键字段照抄"这三道闸；放宽检索阈值或 System Prompt 约束需要单独说明并附回归用例。
4. **外科手术式改动**：只改与你的目标直接相关的代码，不顺手重构无关逻辑；发现死代码提 Issue，不在无关 PR 里删除。

## 提交前自检

```bash
python tools/test_offline.py          # 全绿
python main.py doctor                 # 如果你改了配置/接入逻辑（需真实凭据）
```

- [ ] 增加了覆盖你改动的离线测试
- [ ] 全量离线测试通过
- [ ] 无敏感信息、无真实数据
- [ ] 文档（README / docs / .env.example）同步更新

## 提交规范

`type: 简短描述`，type 取 `feat / fix / docs / test / refactor / chore`。
例如：`fix: 收紧追问判定，避免短独立问题被拼接`。

## 如何扩展业务层

参见 [docs/EXTENDING.md](docs/EXTENDING.md)。核心问答引擎与业务指令是解耦的，欢迎贡献新的通用扩展示例（放入 `examples/`）。
