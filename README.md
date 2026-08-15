# Enterprise Knowledge Copilot · 企业研发知识智能助手

面向企业研发团队的知识服务平台。系统以 Knowledge Space 组织技术文档、API 规范、故障记录和产品资料，在保留原有 RAG 技术链路的基础上，为每次问答限定知识边界并返回可审计引用。

## 已实现功能

- PDF、DOCX、Markdown、TXT 上传与持久化
- 扫描 PDF 自动使用本地 RapidOCR/ONNX Runtime 识别，Tesseract 可作为备用引擎
- PDF 与 DOCX 表格保留表头、行列和单元格关系后进入切块与索引
- PDF 双栏阅读顺序恢复、重复页眉/页脚与出版声明清理、低文本页检测
- DOCX 标题样式识别、表格转可检索文本
- Markdown/中文章节标题识别
- 标题感知、句子边界优先、带重叠的语义切块
- 切块检查器：查看标题、页码、字符数和完整内容
- Qdrant 本地向量库 + SQLite 元数据
- BGE-M3 本地中文语义向量（1024 维，模型缓存位于 D 盘）
- BM25 + Dense 多查询召回，使用 RRF 融合不同分数尺度
- BGE Reranker V2 M3：召回 30 条后按问题复杂度精排 3—6 条，256 token 截断、批量推理
- Qwen3.5-2B 本地模型基于对话历史改写问题并生成多路检索表达
- 标准化事故文档采用受控工作流，自动补齐现象、根因、修复、验证和回滚章节，避免小模型错引或反向改写故障原因
- 文件名、章节、页码上下文增强向量，原文仍用于最终引用
- 相邻切块、近重复证据去冗余和多文档结果平衡
- llama.cpp Vulkan 本地推理与 OpenAI 兼容 Chat API
- llama.cpp 启动时优先选择独立显卡，并支持通过 `LLAMA_DEVICE`、`LLAMA_CTX_SIZE` 固定推理设备和上下文
- 严格基于证据回答、引用编号、低相关度拒答
- 长回答默认提供 1800 token 额度，触及长度上限时自动续写一次并完整收尾
- 未配置 API 时的离线向量与原文摘录演示模式
- 文档去重、删除、检索实验台和完整中文界面
- 查询意图路由与自适应 `top_k`：精确、事实、比较、多跳、宽泛五类路径
- 单文档增量更新、持久化后台索引队列与任务状态查询
- `viewer/editor/admin` 权限、审计日志、JSON 请求日志、JSON/Prometheus 监控指标
- 邀请制企业账号、scrypt 密码哈希、HttpOnly Cookie 会话、登录限流与账号停用
- 用户身份、会话和消息持久化，支持历史会话恢复、重命名与删除
- 文档、向量检索结果、后台任务、评测结果和审计记录按用户隔离
- 企业 Knowledge Space 管理，支持按团队或业务域隔离文档与检索范围
- 企业租户 `tenant_id`、全局角色和 Knowledge Space 授权组成的 RBAC 权限模型
- Domain Router 自动识别 API 查询、故障排查、技术方案与产品流程，并选择匹配知识域
- 技术、故障和流程问题分别使用可审计的结构化回答模板
- 文档版本、作者、源更新时间、标签和生命周期元数据
- 智能问答与检索实验支持知识域范围，引用返回知识域和文档版本
- `ai_rag_eval_v2` 104题人工智能领域黄金集、baseline/optimized 对照实验与分层指标

## 企业知识接口

- `GET/POST /api/knowledge-spaces`：列出或创建当前用户的知识域
- `GET/PATCH/DELETE /api/knowledge-spaces/{id}`：查看、修改或归档知识域
- `GET /api/knowledge-spaces/{id}/documents`：查看知识域内文档
- `GET/POST/DELETE /api/knowledge-spaces/{id}/permissions`：查看、授予或撤销用户/角色权限
- `GET /api/documents?space_id={id}`：按知识域筛选文档
- 文档上传与更新表单支持 `space_id`、`document_version`、`author`、`source_updated_at`、`tags` 和 `lifecycle_status`
- `/api/chat` 与 `/api/search` 请求支持 `space_ids`，后端会与用户可访问文档求交集

## 现有工程接口

- `POST /api/documents/background`：后台上传、解析、OCR、切块和索引
- `PUT /api/documents/{id}` 与 `PUT /api/documents/{id}/background`：稳定文档 ID 的增量更新
- `GET /api/jobs`、`GET /api/jobs/{id}`：查看后台任务状态
- `GET /api/evaluation/questions`、`POST /api/evaluation/run`：运行版本化 AI 问题集评测
- `GET /api/metrics`、`GET /metrics`：JSON 与 Prometheus 指标
- `GET /api/audit-logs`：管理员审计记录
- `GET /api/users/me`：查看当前用户身份和角色
- `GET/POST /api/conversations`：查看或创建当前用户会话
- `GET/PATCH/DELETE /api/conversations/{id}`：恢复、重命名或删除会话

浏览器使用企业邮箱和密码登录，服务端只保存 scrypt 密码哈希与随机会话摘要，Cookie 设置为 HttpOnly、SameSite=Strict；前端脚本无法读取会话令牌。系统不开放公共注册，由管理员在“成员与权限”中生成 72 小时一次性邀请链接。`viewer`、`editor`、`admin` 全局角色与 Knowledge Space 授权共同决定访问范围。`X-API-Key` 仅保留给索引脚本、健康预热等服务端调用，Cloudflare 前端代理不会把服务密钥赋予浏览器用户。

演示账号可通过 `scripts/seed_demo_users.py` 初始化或重置，密码必须通过命令参数传入，不会写入 Git 仓库：

```powershell
D:\ragagent-runtime\.venv\Scripts\python.exe scripts\seed_demo_users.py `
  --admin-password "your-strong-admin-password" `
  --editor-password "your-strong-editor-password" `
  --viewer-password "your-strong-viewer-password"
```

## 目录

```text
app/                    Web 界面
backend/api/            FastAPI 应用、依赖与分组路由
backend/core/           配置、共享请求模型与安全组件
backend/rag/            文档解析、切块、向量、检索、重排与生成
backend/knowledge/      企业知识域生命周期与租户安全检索范围
backend/agent/          查询意图分类及后续受控工作流边界
backend/evaluation/     评测数据、指标与评测流水线
backend/database/       当前 SQLite 持久化适配器
backend/workers/        后台索引任务
backend/observability/  结构化日志与运行指标
backend/app/            旧启动入口和导入路径兼容层
backend/tests/          解析、切块和端到端测试
sample_docs/            虚构演示知识
start-demo.ps1          一键启动前后端
stop-demo.ps1           停止演示服务
.env.example            模型与检索参数模板
```

后端模块边界和兼容策略见 `backend/ARCHITECTURE.md`。原有
`backend.app.main:app` 启动命令保持有效，原有 API 路径继续兼容；聊天响应新增 `conversation_id`，用于继续同一会话。
FastAPI调用示例和接口字段说明见 `backend/api/README.md`。

知识库文件、SQLite 和 Qdrant 数据默认保存在 `D:\ragagent-runtime\data`，Python 环境默认保存在 `D:\ragagent-runtime\.venv`，避免占用 C 盘。

## 配置本地 Qwen3.5

本项目默认使用 D 盘中的 Qwen3.5-2B Q4_K_M 和 llama.cpp，不需要外部大模型密钥：

```dotenv
LLM_API_BASE=http://127.0.0.1:8081/v1
LLM_API_KEY=local-only
LLM_MODEL=Qwen3.5-2B-Q4_K_M
LLAMA_DEVICE=auto
LLAMA_CTX_SIZE=4096
EMBEDDING_BACKEND=bge-m3
EMBEDDING_MODEL=BAAI/bge-m3
RERANKER_ENABLED=true
RERANKER_MODEL=BAAI/bge-reranker-v2-m3
RERANKER_TOP_N=4
RERANKER_MAX_LENGTH=256
RERANKER_BATCH_SIZE=4
RETRIEVAL_CANDIDATE_LIMIT=30
RETRIEVAL_TOP_K=4
USE_LOCAL_EMBEDDINGS=true
```

Qwen3.5 负责问题改写和依据检索证据生成回答；文档 Embedding 使用本地 `BAAI/bge-m3`，重排使用 `BAAI/bge-reranker-v2-m3`，整条问答链路无需连接外部模型 API。若以后改用外部 Embedding 服务，可以将 `EMBEDDING_BACKEND` 改为 `api`，并单独填写 `EMBEDDING_API_BASE` 和 `EMBEDDING_API_KEY`。

模型文件保存在 `D:\ragagent-runtime\models`，llama.cpp 位于 `D:\ragagent-runtime\llama.cpp`。Qwen GGUF 文件位于 `D:\ragagent-runtime\models\llm`；BGE 下载脚本为 `backend\download-models.ps1`。切换 Embedding 模型、维度或上下文策略后，系统会使用新的索引 profile 隔离旧向量；调用 `POST /api/index/rebuild` 可以从保留的原文件重建现有知识库。

若本地 Qwen 服务未启动，系统仍可完整演示上传、解析、切块、BGE 向量索引、混合检索、重排与引用查看；将 `LLM_API_KEY` 留空后，答案会以“相关原文摘录”形式返回。若机器资源不足，可把 `EMBEDDING_BACKEND=hash`、`RERANKER_ENABLED=false` 作为轻量回退模式。

## 启动

首次使用先安装包含本地模型运行时的依赖：

```powershell
D:\ragagent-runtime\.venv\Scripts\python.exe -m pip install -r backend\requirements-dev.txt
powershell -ExecutionPolicy Bypass -File backend\download-models.ps1
```

然后在项目目录运行：

```powershell
powershell -ExecutionPolicy Bypass -File .\start-demo.ps1
```

然后打开：

- Web 界面：<http://localhost:3000>
- RAG API 文档：<http://127.0.0.1:8000/docs>
- 本地模型接口：<http://127.0.0.1:8081/v1/models>

启动脚本会先加载本地 Qwen3.5，再预热 BGE-M3 与 Reranker；首次冷启动通常需要一到三分钟，之后问答无需再次加载模型。

停止服务：

```powershell
powershell -ExecutionPolicy Bypass -File .\stop-demo.ps1
```

## Docker Compose 单机部署

项目已提供前端、FastAPI 和本地 Qwen 三服务的 Compose 配置，模型与知识库
继续保存在 D 盘，不打包进镜像。详细步骤见
[`backend/deployment/README.md`](backend/deployment/README.md)。

Docker Desktop 启动后可运行：

```powershell
Copy-Item .\backend\deployment\compose.env.example `
  .\backend\deployment\compose.env
powershell -ExecutionPolicy Bypass `
  -File .\backend\deployment\docker-up.ps1
```

## 演示路线

1. 打开“企业知识中心”，查看知识域、文档和切块统计，并创建一个业务知识域。
2. 进入“知识域与文档”，填写版本、作者和标签后上传资料，检查结构化切块。
3. 打开“检索实验”，选择知识域并检查 Dense、BM25、RRF 与 Rerank 结果。
4. 回到“智能问答”，限定知识域提问，点击引用查看文档、章节、版本和原文证据。
5. 切换知识域或提出无答案问题，验证数据边界与拒答行为。

推荐问题：

- RAG 与模型微调有什么本质区别，应该如何选择？
- Transformer 为什么能并行处理序列？
- AI 智能体如何防止提示注入和越权操作？
- 大模型项目从 PoC 到生产需要哪些技术栈？

## 测试

```powershell
D:\ragagent-runtime\.venv\Scripts\python.exe -m pytest backend\tests -q -p no:cacheprovider
```

前端构建：

```powershell
pnpm run build
```

独立运行104题RAG评测：

```powershell
D:\ragagent-runtime\.venv\Scripts\python.exe `
  -m backend.evaluation.run_eval `
  --config backend\evaluation\config.yaml
```

最新完整检索报告见
[`backend/evaluation/report.md`](backend/evaluation/report.md)，每次运行的JSON明细和
Markdown快照保存在 `backend/evaluation/results/`。本轮 CPU Reranker、Top-K
取舍和自适应路由的实测结论见
[`backend/evaluation/optimization_report.md`](backend/evaluation/optimization_report.md)。

## 检索链路

```text
用户问题
  → Domain Router 判断 API / 故障 / 技术 / 产品领域
  → RBAC 过滤可访问知识域并自动选择匹配领域
  → 本地 Qwen3.5 独立问题改写 + 同义检索表达
  → BGE-M3 Dense 召回 + BM25 关键词召回
  → RRF 融合前 30 个候选
  → 查询路由选择精确/事实/比较/多跳/宽泛策略，最终保留 3—6 条证据
  → BGE Reranker 重排并保留前 K 条
  → 低相关度拒答 / 领域回答模板 / 本地 Qwen3.5 严格依据证据回答
```

## 当前边界

- 数字版 PDF 直接解析，扫描版 PDF 使用本地 RapidOCR；低置信或无法识别的页面会在文档 warnings 中明确标记。
- 本地 Qdrant 模式适合 Demo 和中小知识库；生产环境应使用独立 Qdrant 服务并配置备份与鉴权。
- BGE-M3 和 Reranker 在纯 CPU 环境可以运行，但首次加载和文档索引会明显慢于轻量哈希模式；有 CUDA 环境时可把两个 `*_DEVICE` 配置改为 `cuda`。
- 本地模型只监听 `127.0.0.1:8081`，并使用仅限本机的 API key；前端不会接触该凭据。
