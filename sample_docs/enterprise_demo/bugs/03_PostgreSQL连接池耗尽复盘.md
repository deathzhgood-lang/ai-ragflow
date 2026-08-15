---
doc_id: BUG-PG-POOL-001
title: PostgreSQL 连接池耗尽事故复盘
version: 1.0.0
status: active
owner: 数据平台组
updated_at: 2026-07-02
knowledge_space: bug-records
tags: [PostgreSQL, 连接池, 流式导出, P1]
document_classification: internal-planning
---

# PostgreSQL 连接池耗尽事故复盘

## 现象

任务 API 返回 `DB_POOL_TIMEOUT`，数据库 CPU 只有 45%，但应用池内可用连接为 0。故障持续 19 分钟，影响所有租户的写操作。

## 证据链

- `pg_stat_activity` 显示大量 `idle in transaction`，来源均为报表导出接口。
- 导出客户端中途取消下载后，生成器未执行关闭逻辑。
- 数据库连接一直持有事务，直到服务器侧 30 分钟超时。
- 普通查询与导出共用同一个连接池，导致故障扩散。

## 修复

1. 流式响应在正常完成、异常和客户端断开时都进入 `finally`，回滚事务并释放连接。
2. 导出改用只读独立连接池，最大 10 个连接；普通业务池不再被占用。
3. 设置 `idle_in_transaction_session_timeout=60s`，应用查询超时 15 s。
4. 监控池等待队列、借出连接时长和 `idle in transaction` 数量。

## 防回归测试

同时启动 20 个大报表导出并随机中断一半连接，60 秒内连接必须全部回收；普通任务写入 P95 不得超过基线 20%。
