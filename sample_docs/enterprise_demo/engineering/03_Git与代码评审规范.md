---
doc_id: ENG-GIT-001
title: Git 分支与代码评审规范
version: 1.0.0
status: active
owner: 技术委员会
updated_at: 2026-07-17
knowledge_space: engineering-docs
tags: [Git, Pull Request, Code Review, CI]
document_classification: internal-planning
---

# Git 分支与代码评审规范

## 分支策略

`main` 始终保持可部署。功能分支使用 `feature/`，修复使用 `fix/`，紧急生产修复使用 `hotfix/`。普通开发禁止直接推送 `main`，必须通过 Pull Request 合并。

## 提交要求

一次提交只表达一个可解释变更，提交信息使用“动作 + 对象”，例如 `Add knowledge space permission checks`。禁止提交 `.env`、访问密钥、模型、运行数据库、客户原文和大体积构建产物。

## Pull Request 内容

- 说明变更目的、用户影响和风险。
- 标注数据库迁移、环境变量和兼容性变化。
- 提供验证方式；效果优化需附评测配置和指标。
- UI 变更附截图；API 变更更新 OpenAPI 或接口文档。

## 合并门槛

至少一名非作者评审者批准；自动化测试、类型检查和密钥扫描通过；高风险权限、数据删除和迁移代码由模块负责人复核。紧急修复可先恢复服务，但须在 24 小时内补齐复盘和测试。

