# 多阶段构建：runtime（生产）+ offline-tests（CI/本地离线验证）
FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS runtime

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 TZ=Asia/Shanghai
ENV KB_LOCAL_DIR=/app/kb_source DATA_DIR=/app/data
WORKDIR /app

# 依赖按哈希锁定安装，可复现
COPY requirements.lock ./
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install --timeout 120 --require-hashes -r requirements.lock \
    && python -c "import shutil,tzdata; shutil.copytree(tzdata.__path__[0]+'/zoneinfo','/usr/share/zoneinfo',dirs_exist_ok=True)" \
    && groupadd --gid 10001 bot \
    && useradd --uid 10001 --gid 10001 --no-create-home bot \
    && mkdir -p /app/data && chown bot:bot /app/data

COPY --chown=10001:10001 *.py ./
COPY --chown=10001:10001 feishu/ ./feishu/
COPY --chown=10001:10001 kb/ ./kb/
COPY --chown=10001:10001 llm/ ./llm/
COPY --chown=10001:10001 referral/ ./referral/
COPY --chown=10001:10001 data/kb_source/ ./kb_source/

USER 10001:10001
CMD ["python", "main.py"]

# 离线测试阶段：只装 pytest，关闭网络的测试入口
FROM runtime AS offline-tests
USER root
RUN pip install --no-cache-dir pytest==8.3.5
COPY --chown=10001:10001 tests/ ./tests/
COPY --chown=10001:10001 tools/ ./tools/
COPY --chown=10001:10001 data/kb_source/ ./data/kb_source/
COPY --chown=10001:10001 pytest.ini ./pytest.ini
RUN mkdir -p /app/.pytest_tmp /app/.pytest_cache && chown -R 10001:10001 /app/.pytest_tmp /app/.pytest_cache
USER 10001:10001
RUN python tools/test_offline.py --basetemp=/tmp/offline-tests

FROM runtime AS production
