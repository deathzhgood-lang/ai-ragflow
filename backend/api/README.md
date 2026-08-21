# FastAPI接口说明

## 服务入口

推荐使用新的API应用入口：

```powershell
D:\ragagent-runtime\.venv\Scripts\python.exe -m uvicorn backend.api.app:app --host 127.0.0.1 --port 8000
```

为兼容已有脚本，`backend.app.main:app`仍然可用，并指向同一个FastAPI应用。

启动后可以访问：

- Swagger UI：`http://127.0.0.1:8000/docs`
- ReDoc：`http://127.0.0.1:8000/redoc`
- OpenAPI JSON：`http://127.0.0.1:8000/openapi.json`

## 健康检查

```http
GET /api/health
```

用途：检查API、LLM、Embedding、Reranker、OCR、检索模式和鉴权状态。

PowerShell示例：

```powershell
Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/health"
```

成功状态码：`200`

## 上传文档

```http
POST /api/documents
Content-Type: multipart/form-data
```

表单字段：

| 字段 | 类型 | 必填 | 说明 |
|---|---|---:|---|
| `file` | file | 是 | PDF、DOCX、Markdown或TXT，最大30MB |
| `space_id` | string | 否 | 所属 Knowledge Space；不传时进入默认知识域 |
| `document_version` | string | 否 | 企业文档版本，如 `v2.1` |
| `author` | string | 否 | 作者或维护团队 |
| `source_updated_at` | string | 否 | 原始资料更新时间 |
| `tags` | string | 否 | JSON数组或逗号分隔标签 |
| `lifecycle_status` | string | 否 | `active`、`deprecated` 或 `archived` |

PowerShell示例：

```powershell
curl.exe -X POST "http://127.0.0.1:8000/api/documents" `
  -F "file=@D:\docs\rag.md" `
  -F "space_id=your-space-id" `
  -F "document_version=v2.1" `
  -F "author=研发平台组" `
  -F "tags=FastAPI,部署,API"
```

成功状态码：`201`

响应包含文档ID、文件类型、页数、切块数、索引配置和解析警告。

## 知识问答

```http
POST /api/chat
Content-Type: application/json
```

请求示例：

```json
{
  "question": "RAG和模型微调有什么区别？",
  "history": [],
  "top_k": null,
  "space_ids": ["your-space-id"],
  "document_ids": null,
  "conversation_id": null
}
```

PowerShell示例：

```powershell
$body = @{
  question = "RAG和模型微调有什么区别？"
  history = @()
} | ConvertTo-Json

Invoke-RestMethod `
  -Uri "http://127.0.0.1:8000/api/chat" `
  -Method Post `
  -ContentType "application/json" `
  -Body $body
```

成功状态码：`200`

响应包含：

- `answer`：最终回答
- `conversation_id`：服务端持久化会话ID，后续提问携带它即可继续对话
- `sources`：引用的文档切块和检索得分
- `space_ids`：本次使用的显式知识域范围
- `grounded`：是否检索到足够证据
- `mode`：模型回答或离线摘录模式
- `model`：生成模型
- `plan`：查询路由、自适应top-k和候选数量
- `router.domain`：`api`、`troubleshooting`、`technical`、`product` 或 `general`
- `router.answer_template`：本次使用的技术、故障、流程、摘要或通用回答模板
- `space_ids`：Domain Router 与权限系统最终选中的知识域
- `elapsed_ms`：总响应时间

首次提问不传 `conversation_id`，服务端会自动创建会话。后续请求只需携带返回的 ID，服务端会读取最近历史消息；旧客户端仍可继续传 `history`，首次创建时会自动导入最近六条。

## 企业知识域

```http
GET    /api/knowledge-spaces
POST   /api/knowledge-spaces
GET    /api/knowledge-spaces/{space_id}
PATCH  /api/knowledge-spaces/{space_id}
DELETE /api/knowledge-spaces/{space_id}
GET    /api/knowledge-spaces/{space_id}/documents
GET    /api/knowledge-spaces/{space_id}/permissions
POST   /api/knowledge-spaces/{space_id}/permissions
DELETE /api/knowledge-spaces/{space_id}/permissions
```

创建示例：

```json
{
  "name": "backend-docs",
  "type": "engineering",
  "description": "后端接口、部署手册与故障处理记录",
  "visibility": "restricted"
}
```

知识域属于当前企业租户，并由所有者或管理员授权给用户、角色。文档上传、检索和问答都会校验访问权限；不存在或无权访问的知识域统一返回 `404`。含文档的知识域不能直接归档，避免产生失去归属的企业资料。

权限授权示例：

```json
{
  "subject_type": "user",
  "subject_id": "member-02",
  "permission": "viewer"
}
```

`tenant_id` 是企业数据隔离边界；`viewer/editor/admin` 控制全局操作能力，知识域权限进一步控制单个 Space 的查看、上传与管理。Domain Router 只能从当前用户有权访问的知识域中选择，不会绕过 RBAC。

## 用户与会话

```http
GET /api/users/me
GET /api/conversations
POST /api/conversations
GET /api/conversations/{conversation_id}
PATCH /api/conversations/{conversation_id}
DELETE /api/conversations/{conversation_id}
```

- 当前用户接口返回稳定的 `id`、显示名和角色。
- 会话详情包含按时间排序的用户消息、模型回答、引用、路由决策和响应时间。
- 所有会话操作都会校验当前用户，其他用户的会话统一返回 `404`。
- 文档列表、切块、检索、后台任务和评测实验使用同一用户边界，不会跨用户召回。

## 鉴权

### 浏览器企业账号

浏览器首先登录，后续同源请求自动携带 HttpOnly 会话 Cookie：

```http
POST /api/auth/login
Content-Type: application/json

{"email":"admin@company.local","password":"your-password"}
```

相关接口：

```http
POST /api/auth/login
POST /api/auth/refresh
POST /api/auth/logout
GET  /api/auth/me
POST /api/auth/change-password
POST /api/auth/accept-invitation

GET   /api/admin/users
GET   /api/admin/invitations
POST  /api/admin/invitations
PATCH /api/admin/users/{user_id}/role
PATCH /api/admin/users/{user_id}/status
```

不提供公开注册接口。管理员创建邀请后，把返回的 token 组成 `/?invite={token}` 链接发给成员；邀请 72 小时内仅能使用一次。登录失败达到阈值会临时限流，停用账号会立即撤销全部会话。

### 服务端 API Key

索引脚本、模型预热或受信任系统集成可使用以下任一请求头：

```http
X-API-Key: your-key
```

或：

```http
Authorization: Bearer your-key
```

API Key 身份仍可配置独立租户和角色，但不应下发到浏览器：

```dotenv
AUTH_ENABLED=true
RAG_API_KEYS={"viewer-key":{"user_id":"member-01","tenant_id":"enterprise-a","name":"成员一","role":"viewer"},"editor-key":{"user_id":"member-02","tenant_id":"enterprise-a","name":"成员二","role":"editor"}}
```

## 通用响应

每个请求都会在响应头返回：

```http
X-Request-ID
```

常见错误状态：

| 状态码 | 含义 |
|---:|---|
| `400` | 文件或请求参数不合法 |
| `401` | 登录会话失效，或缺少/使用了无效访问密钥 |
| `403` | 当前角色权限不足 |
| `404` | 文档或任务不存在 |
| `502` | 模型服务调用失败 |
| `500` | 未处理的服务端错误 |
