# 后端模块结构

本轮重构只调整目录和模块职责，不改变RAG业务行为、API路径、数据格式、模型或检索参数。

## 依赖方向

```text
backend.api
  -> backend.core
  -> backend.rag
  -> backend.agent.intent_classifier
  -> backend.database
  -> backend.workers
  -> backend.observability
  -> backend.evaluation
```

## 模块职责

- `api/`：创建FastAPI应用，组织依赖并按能力注册Router。
- `api/routers/health.py`：健康检查。
- `api/routers/documents.py`：文档上传、更新、删除和切块查看。
- `api/routers/chat.py`：检索实验和知识问答。
- `api/routers/users.py`：当前用户身份。
- `api/routers/conversations.py`：会话列表、详情、重命名和删除。
- `api/routers/operations.py`：索引、模型预热、任务和演示数据。
- `api/routers/evaluation.py`：评测集和评测执行。
- `api/routers/monitoring.py`：指标和审计日志。
- `core/`：环境配置、共享Pydantic模型和现有API-Key权限。
- `rag/`：文档加载、切块、Embedding、混合检索、重排、向量存储和生成。
- `agent/`：现有意图分类器以及后续受控工作流和工具调用边界。
- `evaluation/`：版本化测试集、评测指标和执行流水线。
- `database/`：SQLite 用户、会话、消息、文档、任务和审计持久化。
- `workers/`：当前后台索引任务实现。
- `observability/`：结构化日志、请求指标和Prometheus输出。

## 兼容策略

`backend/app/`保留轻量兼容文件，将旧导入路径转发到新模块。当前启动脚本使用正式入口：

```text
backend.api.app:app
```

旧的`backend.app.main:app`仍然指向同一个应用。新代码应优先从
`backend.api`、`backend.rag`、`backend.core`等新包导入。

## 数据隔离边界

认证层将每个访问密钥映射为稳定 `user_id`。API 会将该身份传入会话、文档、检索、后台任务、评测和审计模块：

```text
API Key -> Principal(user_id) -> SQLite owner_id/user_id
                              -> 允许访问的 document_id 列表
                              -> Dense/BM25/Rerank 共同过滤
```

历史单用户数据在启动时自动归属 `local-demo`，不需要重建原有知识库。Qdrant 仍以 `document_id` 过滤，文档所有权由 SQLite 权威校验，因此旧向量可以原地兼容。

## 当前生产化边界

- 本地单机仍使用 SQLite 和嵌入式 Qdrant；水平扩展时应替换为 PostgreSQL、独立 Qdrant 与分布式任务队列。
- Router Agent 已实现受控的知识查询、文档总结和普通聊天工作流；真实业务数据工具仍需按场景接入。
- 104 条评测集、对照实验和 Docker Compose 已具备；生产上线仍需完成 HTTPS、限流、密钥托管、备份恢复和压测验收。
