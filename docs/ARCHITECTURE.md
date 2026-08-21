# 系统架构说明

## 1. 设计目标

Enterprise Knowledge Copilot 面向企业研发知识查询、故障排查、规范检索与新人学习。系统将知识治理、权限过滤、检索优化和可信生成拆成明确模块，避免把所有逻辑堆叠在单一聊天接口中。

## 2. 服务边界

| 服务 | 端口 | 职责 |
|---|---:|---|
| React Web Console | 3000 | 知识中心、文档管理、问答、检索实验与权限管理 |
| FastAPI Application | 8000 | 用户会话、知识域、文档、RAG、评测、日志与监控 |
| Knowledge Service API | 8100 | 向 DevFlow 等受信 Agent 提供严格契约的只读检索能力 |
| llama.cpp | 8081 | 托管本地 Qwen3.5 GGUF，提供 OpenAI 兼容接口 |

## 3. 文档索引链路

```text
上传文件
  -> 文件类型识别与安全校验
  -> PDF / DOCX / Markdown / TXT 解析
  -> 扫描页 OCR、表格结构恢复、双栏顺序处理
  -> 标题感知 Chunk 与 overlap
  -> 补充文档名、章节、页码、版本、作者、标签和更新时间
  -> BGE-M3 Embedding
  -> Qdrant 向量索引 + BM25 关键词索引
  -> SQLite 保存文档、任务、归属和索引状态
```

后台索引任务保留稳定文档 ID，支持增量更新、任务状态查询和失败重试。Embedding 模型或维度变化时使用新的索引 profile，避免新旧向量混用。

## 4. 查询链路

```text
用户问题
  -> 会话认证与 tenant 确认
  -> 获取用户有权访问的 Knowledge Space / document_id
  -> Domain Router 判断 API、故障、技术、产品或普通领域
  -> Query Rewrite 生成独立问题与检索表达
  -> BGE-M3 Dense + BM25 双路召回
  -> RRF 融合候选
  -> BGE Cross Encoder Reranker 精排
  -> 根据问题复杂度保留 3 / 4 / 6 条证据
  -> Domain Prompt 与证据约束
  -> Qwen3.5 本地生成
  -> Citation 校验与低证据拒答
```

ACL 在 Dense、BM25 和 Rerank 之前生效。Router 只能从用户已经授权的知识域中选择，不能绕过权限扩大检索范围。

## 5. 权限模型

系统采用三层边界：

1. `tenant_id`：企业级数据隔离边界；
2. `viewer / editor / admin`：控制全局操作能力；
3. Knowledge Space ACL：控制单个知识域的查看、上传和管理权限。

浏览器使用 HttpOnly、SameSite Cookie 会话；外部受信系统使用独立 Service Token。服务端日志不记录 Token、Authorization Header、密码或完整证据正文。

## 6. Citation Contract

每条引用保留：

- 文档 ID 与文档名；
- Knowledge Space；
- 章节、页码、Chunk ID；
- 文档版本与来源更新时间；
- 检索和重排分数；
- 可验证的证据 URI。

这样可以区分“模型回答是否通顺”和“回答是否被知识库证据支持”。

## 7. 可观测性与评测

请求链路记录 request ID、用户、路由决策、检索数量、模型、耗时和错误码。`/metrics` 输出 Prometheus 兼容指标，审计日志记录管理员与文档操作。

Evaluation 模块通过版本化数据集对 chunk、overlap、Top-K、Embedding 和 Reranker 配置进行对照实验，输出检索、生成、拒答和延迟指标。

## 8. 当前部署边界

当前实现适合单机演示和中小规模私有知识库。生产化扩展建议：

- SQLite 替换为 PostgreSQL；
- 嵌入式 Qdrant 替换为独立集群；
- 后台线程任务替换为持久化任务队列；
- LLM、Embedding 和 Reranker 独立部署并配置批处理；
- 接入统一身份源、密钥托管、TLS、WAF、备份和容量告警。
