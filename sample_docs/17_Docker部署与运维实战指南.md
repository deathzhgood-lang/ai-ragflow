---
title: Docker 部署与运维实战指南
kb_id: ai-runbook-docker-deployment
version: 2026.08
updated: 2026-08-04
domain: AI应用开发/部署运维
tags: [Docker, Docker Compose, Healthcheck, Volume, Secret, Reverse Proxy, Backup]
aliases: [Docker如何部署, Docker Compose怎么配置, 容器健康检查, 环境变量配置, 服务编排]
status: verified
---

# Docker 部署与运维实战指南

> 检索摘要：为 FastAPI、向量库和前端提供镜像、Compose、健康检查、持久化、密钥与上线验收方案。

## 本文索引

1. 快速执行清单
2. Dockerfile
3. Compose 编排
4. 环境变量与 Secrets
5. 数据持久化和备份
6. 安全、日志与发布
7. 故障排查与验收
8. 权威来源

## 快速执行清单

1. 每个服务单独构建镜像，固定基础镜像和依赖版本；使用 `.dockerignore` 排除模型、缓存、密钥和构建产物。
2. Compose 声明 backend、frontend、qdrant 等服务、网络、持久卷和 healthcheck；依赖就绪使用 `service_healthy`，不要只依赖启动顺序。
3. 普通配置走环境变量，生产密钥走 Secret；`.env` 不提交 Git，也不要通过前端环境变量暴露服务端密钥。
4. 上传文件、SQLite/Qdrant 数据、模型缓存和日志使用明确卷，并制定快照、校验和、恢复演练与保留策略。
5. 容器内应用监听 `0.0.0.0`，对外只开放必要端口；TLS、鉴权和限流放在网关/反向代理。
6. 上线前执行构建、健康、API、跨用户隔离、重启持久化、备份恢复和资源压测；使用版本标签并保留回滚镜像。

## 2. Dockerfile

```dockerfile
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY backend/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY backend ./backend
CMD ["uvicorn", "backend.api.app:app", "--host", "0.0.0.0", "--port", "8000"]
```

将依赖层放在代码层之前提升缓存命中。生产镜像不包含测试数据、`.git`、本地模型缓存或 `.env`。能使用非 root 用户时使用非 root；写入目录需显式授予权限。

## 3. Compose 编排

```yaml
services:
  qdrant:
    image: qdrant/qdrant:<pinned-version>
    volumes:
      - qdrant_data:/qdrant/storage
    healthcheck:
      test: ["CMD", "sh", "-c", "wget -qO- http://127.0.0.1:6333/readyz >/dev/null"]
      interval: 10s
      timeout: 3s
      retries: 10

  backend:
    build: .
    env_file: [.env]
    depends_on:
      qdrant:
        condition: service_healthy
    ports: ["127.0.0.1:8000:8000"]

volumes:
  qdrant_data:
```

健康接口路径与工具需按镜像实际能力确认。`depends_on` 不能代替应用层重试；数据库在运行中也可能短暂不可用。

## 4. 环境变量与 Secrets

Compose 顶层 `secrets` 可把敏感内容只授予需要的服务。应用应支持从挂载文件读取 Secret，或由平台注入。密钥轮换后重启/热加载策略需明确。日志、异常和健康接口不得返回 Secret。

配置按环境拆分，但保持同一镜像：开发、测试和生产使用不同环境变量、资源限制和外部服务，不通过修改代码切换。

## 5. 数据持久化和备份

明确哪些数据必须持久化：关系数据库、Qdrant Storage/快照、上传原件、评测结果和模型/配置版本。模型缓存可重建但体积大，是否持久化取决于启动时间。备份不是复制正在变化的目录：优先使用数据库/向量库官方快照，再备份元数据并记录一致时间点。

恢复演练包含：新环境启动、恢复数据、检查文档数/Point 数、抽样搜索、权限隔离、哈希与应用版本。只创建过备份但没恢复过不算可用备份。

## 6. 安全、日志与发布

- 只开放前端/网关端口，Qdrant、数据库和本地模型放内部网络。
- 网关负责 HTTPS、请求大小、速率限制、超时和必要的安全 Header。
- 日志输出 stdout/stderr 或集中采集，包含 service/version/request_id，正文脱敏。
- 镜像使用不可变版本或 digest，扫描依赖漏洞；不要长期使用浮动 `latest`。
- 滚动/蓝绿发布前运行迁移和兼容性检查，旧版本必须能读取当前数据或提供明确迁移路径。

## 7. 故障排查与验收

- 后端连不上 `localhost`：容器里的 localhost 是自身，使用 Compose 服务名。
- 容器启动但接口不可达：应用只监听了 `127.0.0.1`，容器内需监听 `0.0.0.0`。
- 重启后数据丢失：写入了容器临时层，检查卷挂载与实际数据目录。
- 启动顺序正确仍失败：依赖只是进程启动而未 ready，增加 healthcheck 与应用重试。
- 镜像巨大：模型、node_modules、缓存或测试文件进入构建上下文；完善 `.dockerignore` 和分层。

验收命令包括 `docker compose config`、构建、启动、查看健康状态、重启、升级/回滚和全新目录恢复。记录 CPU、内存、磁盘、启动时间、P95 延迟和错误率。

## 8. 权威来源

- Docker Compose Secrets：https://docs.docker.com/reference/compose-file/secrets/
- Docker Compose Environment：https://docs.docker.com/compose/how-tos/environment-variables/envvars/
- FastAPI Containers：https://fastapi.tiangolo.com/deployment/docker/

