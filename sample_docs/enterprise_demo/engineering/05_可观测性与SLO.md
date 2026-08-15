---
doc_id: OPS-SLO-001
title: 可观测性、SLI 与 SLO 规范
version: 1.0.0
status: active
owner: SRE 组
updated_at: 2026-07-16
knowledge_space: engineering-docs
tags: [监控, 日志, Trace, SLI, SLO]
document_classification: internal-planning
---

# 可观测性、SLI 与 SLO 规范

## 服务目标

核心问答 API 月度可用性目标为 99.5%；健康检查不代表问答链路完整可用，因此另设端到端探针。交互式问答 P95 首字节目标小于 8 秒，完整回答延迟按问题复杂度分层统计。

## 指标

- API：请求量、状态码、P50/P95/P99、并发与超时。
- 检索：Dense/BM25 候选数、Rerank 耗时、最高分、无结果率。
- 生成：输入输出 token、首字节、完整耗时、拒答率。
- 索引：解析、OCR、切块、Embedding、写库耗时和失败原因。
- 资源：CPU、GPU、内存、显存、磁盘、Qdrant 和数据库连接池。

## 日志与追踪

每个请求生成 `request_id`，串联网关、FastAPI、检索和生成日志。日志不得包含 API 密钥、完整访问令牌、密码或未经脱敏的客户文档全文。检索调试日志保存文档 ID、切块 ID、分数和版本。

## 告警

告警必须可执行，包含影响、仪表盘、负责人和处理手册。单个瞬时超时不触发电话告警；错误率、可用性或数据安全问题达到阈值才升级。

