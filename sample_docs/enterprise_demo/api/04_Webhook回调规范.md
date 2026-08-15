---
doc_id: API-HOOK-001
title: Webhook 回调规范
version: 2.0.0
status: active
owner: 开放平台组
updated_at: 2026-07-11
knowledge_space: api-docs
tags: [Webhook, HMAC, 重试, 幂等, 事件]
document_classification: internal-planning
---

# Webhook 回调规范

## 事件格式

请求头包含 `X-Event-ID`、`X-Event-Type`、`X-Delivery-Timestamp` 和 `X-Signature-SHA256`。请求体包含 `event_id`、`event_type`、`occurred_at`、`tenant_id` 和 `data`。首批事件包括 `document.indexed`、`document.failed`、`evaluation.completed` 与 `incident.created`。

签名原文为 `timestamp + "." + raw_body`，使用订阅密钥计算 HMAC-SHA256。接收方必须使用原始字节验证签名，并拒绝与当前时间相差超过 5 分钟的请求，以降低重放风险。

## 投递与重试

只有 HTTP 2xx 表示成功。超时、网络失败、408、425、429 和 5xx 会重试；其他 4xx 视为永久失败。重试间隔为 1 分钟、5 分钟、30 分钟、2 小时、8 小时，最多 5 次。

平台保证至少投递一次，不保证只投递一次，也不保证不同事件严格有序。接收方必须用 `event_id` 建立唯一约束，重复事件直接返回 200。

## 密钥轮换

轮换期间新旧两个密钥并行有效 24 小时。接收方先验证新密钥，再验证旧密钥；窗口结束后移除旧密钥。禁止把签名密钥写入日志或前端代码。

重复投递案例见 `BUG-HOOK-DUP-001`。
