---
doc_id: API-RAG-001
title: 知识空间与问答 API
version: 1.0.0
status: active
owner: RAG 平台组
updated_at: 2026-07-18
knowledge_space: api-docs
tags: [Knowledge Space, Chat, Search, Citation, RAG]
document_classification: internal-planning
---

# 知识空间与问答 API

## 知识空间

`POST /api/v1/knowledge-spaces` 创建知识空间，字段包括 `name`、`type`、`description` 和 `visibility`。`type` 支持 `engineering`、`api`、`bug`、`product`、`business` 和 `general`。空间是检索与权限的逻辑边界，不为每个空间单独启动模型。

`GET /api/v1/knowledge-spaces` 只返回当前用户有权访问的空间，同时返回文档数、切块数和最后更新时间。管理员可对用户或角色授予 `viewer`、`editor`、`admin` 权限。

## 知识问答

`POST /api/v1/chat`

请求字段：

- `question`：用户问题。
- `conversation_id`：可选；用于保存会话上下文。
- `space_ids`：可选；用户显式限定的知识空间。
- `top_k`：可选；超出服务端允许范围时自动裁剪。

如果未传 `space_ids`，Domain Router 根据 API、故障、技术或产品意图推荐空间，再与用户可访问空间求交集。任何客户端传入的空间 ID 都不能绕过服务端权限过滤。

响应包含 `answer`、`citations`、`intent`、`domain`、`conversation_id` 和各阶段耗时。每条引用至少包含文档名、章节、切块编号、知识空间和文档版本。

## 检索实验

`POST /api/v1/search` 返回 Dense、BM25、RRF 和 Rerank 后的结果，用于定位召回问题。该接口面向管理员和评测人员，不应向普通访客暴露完整敏感原文。

## 拒答约定

证据不足时返回明确的“当前知识库没有足够依据”，并保留低置信召回摘要用于内部调试；不能让模型依靠常识补写企业事实。

关联文档：`ARCH-SYSTEM-001`、`PROD-ANSWER-001`、`QUALITY-EVAL-001`。

