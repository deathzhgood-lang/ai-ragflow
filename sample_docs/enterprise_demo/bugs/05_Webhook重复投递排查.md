---
doc_id: BUG-HOOK-DUP-001
title: Webhook 重复投递客户问题排查
version: 1.0.0
status: active
owner: 开放平台组
updated_at: 2026-07-06
knowledge_space: bug-records
tags: [Webhook, 重复投递, 幂等, 超时]
document_classification: internal-planning
---

# Webhook 重复投递客户问题排查

## 客户反馈

客户系统对同一“任务完成”事件创建了两张工单，认为平台重复发送数据。

## 调查结果

两次请求的 `X-Event-ID` 相同。第一次客户服务在 12 秒后返回 200，而平台超时为 10 秒，因此第一次被判定失败并进入重试。第二次请求 180 ms 返回 200。平台行为符合至少一次投递语义。

## 解决方案

- 客户按 `event_id` 建立唯一索引，在处理前写入幂等记录。
- 耗时业务先持久化事件并立即返回 200，再由内部队列异步处理。
- 平台控制台突出展示投递次数、响应码、耗时和相同事件 ID。
- 平台不承诺 exactly-once，不能仅通过延长超时掩盖接收方非幂等问题。

## 验证

模拟首次响应超过 10 秒并触发重试，客户侧只产生一条业务记录；重复请求均返回 200。协议细节见 `API-HOOK-001`。
