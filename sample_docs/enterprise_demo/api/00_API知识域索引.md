---
doc_id: API-INDEX-001
title: API 与集成文档索引
version: 1.0.0
status: active
owner: 平台后端组
updated_at: 2026-07-15
knowledge_space: api-docs
tags: [API, OpenAPI, 鉴权, Webhook]
document_classification: internal-planning
---

# API 与集成文档索引

## 文档清单

| 文档编号 | 主题 | 核心检索词 |
|---|---|---|
| API-AUTH-001 | 认证与会话 API | login、access token、refresh token、401 |
| API-RAG-001 | 知识空间与问答 API | knowledge space、chat、search、citation |
| API-FILE-001 | 文件上传与下载 API | multipart、预签名、413、文件校验 |
| API-HOOK-001 | Webhook 回调规范 | 签名、重试、幂等、重复事件 |

## 通用约定

- 正式接口前缀为 `/api/v1`，请求与响应使用 UTF-8 JSON；文件上传除外。
- 客户端必须传递 `X-Request-ID`；未传时网关生成并在响应头返回。
- 时间使用 ISO 8601 UTC，例如 `2026-07-15T08:30:00Z`。
- 错误响应统一包含 `code`、`message`、`request_id` 和可选 `details`。
- 写接口通过 `Idempotency-Key` 或资源版本号保证幂等，具体规则以接口文档为准。
