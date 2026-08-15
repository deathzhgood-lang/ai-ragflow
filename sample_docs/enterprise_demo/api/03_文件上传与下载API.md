---
doc_id: API-FILE-001
title: 文件上传与下载 API
version: 1.5.0
status: active
owner: 文件服务组
updated_at: 2026-07-08
knowledge_space: api-docs
tags: [文件上传, multipart, 预签名, 413, 对象存储]
document_classification: internal-planning
---

# 文件上传与下载 API

## 小文件直传

`POST /api/v1/documents` 使用 `multipart/form-data`，适用于不超过 20 MiB 的文件。字段包括 `file`、`knowledge_space_id`、`document_version`、`author`、`tags` 和 `source_updated_at`。网关请求体上限为 25 MiB，给编码开销保留空间。

支持扩展名：PDF、DOCX、XLSX、PNG、JPG、TXT、MD。服务端同时校验 MIME、文件签名和扩展名；只校验扩展名不满足安全要求。

## 大文件上传

超过 20 MiB 时使用三步流程：

1. `POST /api/v1/file-uploads` 创建上传会话。
2. 客户端使用预签名 URL 分片直传对象存储，每片 8–64 MiB。
3. `POST /api/v1/file-uploads/{upload_id}/complete` 提交分片 ETag 并完成合并。

上传会话 2 小时未完成会失效。完成接口具有幂等性，重复调用返回同一个文件对象。

## 下载

`GET /api/v1/documents/{document_id}/download-url` 返回有效期 5 分钟的预签名地址。下载前校验当前用户对知识空间的访问权限，不能将永久公开 URL 写入数据库。

## 常见错误

| code | HTTP | 处理方式 |
|---|---:|---|
| `FILE_TOO_LARGE` | 413 | 改用分片上传 |
| `FILE_TYPE_NOT_ALLOWED` | 415 | 提示允许类型 |
| `FILE_HASH_MISMATCH` | 422 | 重新上传损坏分片 |
| `UPLOAD_SESSION_EXPIRED` | 410 | 新建上传会话 |

413 排查见 `BUG-FILE-413-001`。
