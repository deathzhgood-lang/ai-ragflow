---
doc_id: API-AUTH-001
title: 认证与会话 API
version: 2.3.0
status: active
owner: 身份服务组
updated_at: 2026-07-12
knowledge_space: api-docs
tags: [认证, JWT, 401, refresh-token, RBAC]
document_classification: internal-planning
---

# 认证与会话 API

## 登录接口

`POST /api/v1/auth/login`

请求字段：`tenant_code`、`email`、`password`。密码连续失败 5 次后账号锁定 15 分钟；接口始终返回通用错误文案，避免泄露邮箱是否存在。

成功响应包含：

- `access_token`：JWT，有效期 30 分钟，只用于 API 访问。
- `refresh_token`：随机不透明令牌，有效期 14 天，只通过 HttpOnly、Secure、SameSite=Lax Cookie 传递。
- `expires_in`：访问令牌剩余秒数。

## 刷新接口

`POST /api/v1/auth/refresh`

刷新令牌采用轮换策略：每次刷新都会废弃旧令牌并签发新令牌。如果旧令牌再次出现，系统撤销该会话链全部令牌并要求重新登录。

## 退出接口

`POST /api/v1/auth/logout`

服务端撤销当前刷新令牌并清理 Cookie。访问令牌在剩余有效期内依靠短 TTL 自然失效；高风险操作还会查询会话撤销版本。

## 401 错误码

| code | 含义 | 客户端处理 |
|---|---|---|
| `AUTH_TOKEN_MISSING` | 未携带访问令牌 | 跳转登录页 |
| `AUTH_TOKEN_EXPIRED` | 访问令牌过期 | 只允许串行刷新一次，然后重放原请求 |
| `AUTH_TOKEN_INVALID` | 签名、签发方或受众不合法 | 清理本地会话并重新登录 |
| `AUTH_SESSION_REVOKED` | 会话已撤销 | 清理会话并提示重新登录 |
| `AUTH_TENANT_MISMATCH` | 令牌租户与资源租户不一致 | 禁止重试并上报安全日志 |

## 权限模型

JWT 只保存 `sub`、`tenant_id`、`role`、`session_version` 等必要字段。业务接口仍需按资源归属校验租户，不能仅依赖前端隐藏按钮。

关联文档：`BUG-AUTH-401-001`、`PROD-RBAC-001`、`SEC-BASELINE-001`。
