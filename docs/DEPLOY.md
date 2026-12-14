# 部署指南

## 容器镜像

`Dockerfile` 采用多阶段构建：

- **runtime**：固定 Python 3.12 基础层，依赖用 `requirements.lock` 哈希安装；非 root 用户运行。
- **offline-tests**：构建阶段先跑离线测试。
- **production**：生产镜像。

```bash
docker build --target production -t feishu-kb-qa-bot:latest .
```

## docker compose

```bash
cp .env.example .env
docker compose up -d --build
docker compose logs -f
```

加固点：

- 只读根文件系统，仅挂 `/app/data` 与 `/tmp`
- 非 root 运行，`cap_drop: ALL`
- 环境变量从 `.env` / Secret 注入，不写死进镜像
- 就绪探针使用 `healthcheck.py`

## 生产建议

1. 用 Secret 注入 `LLM_API_KEY`、`FEISHU_APP_ID`、`FEISHU_APP_SECRET`。
2. ConfigMap 提供非敏感配置。
3. PVC 挂载 `/app/data`。
4. `securityContext` 设置非 root、只读文件系统、seccomp `RuntimeDefault`。
5. readiness / startup 探针执行 `python healthcheck.py`。
6. 镜像按 digest 固定。

## 回滚

保留上一版本镜像与清单；回滚后若知识切片结构变化，重新执行 `python main.py sync`。
