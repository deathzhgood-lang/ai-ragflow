---
doc_id: ARCH-SYSTEM-001
title: 知流 DevMind 系统架构说明
version: 1.2.0
status: active
owner: 平台架构组
updated_at: 2026-07-20
knowledge_space: engineering-docs
tags: [系统架构, RAG, FastAPI, Qdrant, Qwen]
document_classification: internal-planning
---

# 知流 DevMind 系统架构说明

## 业务边界

DevMind 负责企业研发知识的采集、解析、检索、问答、引用和质量评测，不负责直接执行生产变更。执行类动作由独立 Agent 平台完成，并通过受控工具接口调用。

## 在线问答链路

1. React 前端将问题、会话 ID 和可选知识空间发送给 FastAPI。
2. Router 判断 API 查询、故障排查、技术方案、产品流程或普通聊天。
3. 权限服务根据 `tenant_id`、`user_id`、全局角色和空间授权确定可检索文档。
4. Query Rewrite 生成独立问题和同义检索表达。
5. BGE-M3 Dense 召回与 BM25 关键词召回并行执行。
6. RRF 融合候选，BGE Cross Encoder Reranker 进行二阶段排序。
7. Qwen 使用领域模板生成回答；证据不足时拒答。
8. 返回引用、检索阶段得分、耗时并写入会话与审计日志。

## 文档索引链路

上传文件先经过类型校验和 SHA-256 去重，再执行 PDF/DOCX/Markdown/TXT 解析。扫描 PDF 进入 OCR；表格保留表头与行关系。标题感知切块后生成 BGE-M3 向量，写入 Qdrant，并将文档、切块和元数据写入业务数据库。

## 关键设计

- Knowledge Space 是权限与检索的逻辑边界。
- 向量数据库保存语义索引，业务数据库保存用户、权限、会话和文档元数据。
- 检索结果必须带 `document_id`、`chunk_id` 和版本，才能生成可审计引用。
- Router 是受控工作流，不允许模型任意选择未授权工具。

关联文档：`API-RAG-001`、`SEC-BASELINE-001`、`QUALITY-EVAL-001`。

