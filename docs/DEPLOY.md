# 部署指南

## 容器镜像

`Dockerfile` 采用多阶段构建：

- **runtime**：固定 Python 3.12 基础层（按 digest 锁定）、依赖用 `requirements.lock` 哈希安装；创建 UID/GID 10001 的非 root 用户，只把运行所需代码与知识库拷入；`USER 10001:10001`。
- **offline-tests**：在临时阶段装 pytest，运行 `python tools/test_offline.py`，把测试前置到镜像构建阶段。
- **production**：从 runtime 派生，供生产使用。

```bash
docker build --target production -t feishu-kb-qa-bot:latest .
```

## docker compose

```bash
cp .env.example .env        # 填好你的凭据
docker compose up -d --build
docker compose logs -f
```

`docker-compose.yml` 做了以下加固：

- 只读根文件系统（`read_only: true`），仅挂 `/app/data`（知识索引与运行态数据）和 `/tmp` 为可写卷。
- 非 root 运行、`cap_drop: ALL`、禁止权限提升、启用 seccomp 默认策略。
- 环境变量通过 `.env` / `env_file` 注入，不写死在镜像里。
- 就绪探针用 `healthcheck.py`（只读本地状态，不访问外部接口）。

> 首次启动会先做一次知识库同步；若索引为空，进程会主动退出，避免"空库被误认为部署成功"。

## 生产加固清单

| 项 | 做法 |
|---|---|
| 依赖可复现 | `pip install --require-hashes -r requirements.lock` |
| 基础镜像固定 | `FROM python:3.12-slim@sha256:...` |
| 最小权限 | 非 root UID/GID 10001，drop 全部 capabilities，禁止提权 |
| 只读文件系统 | `read_only: true`，只挂数据卷与 /tmp |
| 敏感信息 | 平台 Secret 注入，`.env` 不进镜像 / Git |
| 可观测 | `/tmp/kb-qa-bot-health.json` 就绪状态 + 告警 webhook（可选） |
| 日志 | `sdk_log.py` 过滤连接 URL / payload / 异常 |
| 优雅退出 | `terminationGracePeriod` 留出WebSocket收尾时间 |

## 在 Kubernetes 上

本项目不绑定具体集群。要点：

1. 用 Secret 提供 `LLM_API_KEY`、`FEISHU_APP_ID`、`FEISHU_APP_SECRET` 等，通过 `envFrom.secretRef` 注入。
2. ConfigMap 提供非敏感配置（模型名、检索参数、时区等）。
3. PVC 挂载 `/app/data`，`initContainer` 确保目录可写（只读根文件系统下需预先建目录）。
4. `securityContext` 设置 `runAsNonRoot: true`、`runAsUser: 10001`、只读根文件系统、seccomp `RuntimeDefault`。
5. readiness / startup 探针执行 `python healthcheck.py`。
6. 镜像按 digest 引用，具名 tag 仅作记录。

> 仓库不含任何真实集群的 namespace、镜像仓库地址或凭据引用——这些属于部署方环境，请在自己的清单中填写。

## 回滚

保留上一版本镜像 tag / 清单；回滚时切回上一版本并确认 `/app/data` 索引与新代码兼容（知识切片结构变化时需重新 `sync`）。
