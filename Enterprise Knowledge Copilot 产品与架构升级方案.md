# Enterprise Knowledge Copilot 产品与架构升级方案

> 基于现有 `AI Expert RAG v3.0` 设计。本文是产品与代码改造方案，不代表所有新增能力已经实现。

## 0. 设计原则与真实性边界

### 当前已经实现

- PDF、DOCX、Markdown、TXT 解析，PDF OCR、双栏恢复和原生 PDF/DOCX 表格结构化。
- 标题感知与句界优先 Chunk，BGE-M3 Dense Embedding、Qdrant、BM25、RRF、BGE Reranker。
- Query Rewrite、自适应 Top-K、本地 Qwen3.5-2B 生成、引用溯源。
- 三意图 Router Agent：知识查询、文档总结、普通聊天。
- FastAPI、React、用户与会话、角色 API Key、按用户隔离、增量/后台索引、审计与评测。

### 本方案建议新增

- Knowledge Space、多知识域元数据与文档版本信息。
- API 查询、故障排查、技术方案、产品流程等 Domain Router。
- 面向 Knowledge Space 的 RBAC 权限。
- 分领域结构化回答模板和可审计引用卡片。
- 企业知识中心、版本管理、领域可视化与分阶段检索实验页面。

### 不改变的核心

现有 `document_loader → chunking → BGE-M3 → Qdrant/BM25 → RRF → Reranker → Qwen3.5 → Citation` Pipeline 保持不变。新增能力位于 Pipeline 前后的“知识治理、权限、路由、回答格式和产品界面”层。

---

# 第一部分：重新设计产品定位

## 1. 项目名称

### 五个简历候选名称

1. **Enterprise Knowledge Copilot：企业研发知识智能助手**
2. **DevKnowledge Copilot：企业研发 RAG 知识服务平台**
3. **TechAtlas AI：研发文档与故障知识智能中枢**
4. **KnowledgeOps Copilot：企业知识治理与智能检索平台**
5. **EngMind RAG：企业工程知识检索与决策辅助系统**

### 推荐名称

**Enterprise Knowledge Copilot：企业研发知识智能助手**

原因：`Enterprise` 体现企业数据、权限与治理；`Knowledge` 明确知识获取和理解；`Copilot` 表明系统辅助工程师决策，但不替代人工执行。它还能与第二个“Enterprise AI Agent Platform”形成清晰分工。

## 2. 产品定位

### 一句话定位

Enterprise Knowledge Copilot 是面向企业研发团队的 AI 知识服务平台，将分散的技术文档、API 说明、故障记录、产品规则和新人手册转化为可检索、可引用、可审计的研发知识，并为不同岗位生成结构化答案。

### 它不是什么

- 不是无知识边界的聊天机器人。
- 不是把文件上传后直接塞给大模型的问答壳。
- 不是自动修改代码、调用生产系统的执行型 Agent。
- 不是已经具备企业高可用 SLA 的生产集群。

### 核心价值

| 企业问题 | Copilot 提供的能力 | 可衡量价值 |
|---|---|---|
| 技术文档散落在不同目录和格式 | Knowledge Space + 统一解析索引 | 文档覆盖率、索引新鲜度、检索成功率 |
| API 文档难查、版本容易混淆 | API 领域路由 + 接口级 Chunk + 版本引用 | 首次检索命中率、API 问题平均处理时间 |
| 历史 Bug 只存在聊天或个人经验中 | Bug 记录结构化与故障排查模板 | 重复故障复用率、平均恢复时间 MTTR |
| 新员工不了解系统架构和流程 | 按角色授权的学习路径与带来源问答 | 入职学习周期、重复咨询数量 |
| 企业知识无法持续沉淀 | 文档版本、标签、反馈、过期提醒 | 内容更新及时率、被引用知识数量 |

### 与第二个 Agent 项目的边界

| 项目 | 核心职责 | 输入 | 输出 | 是否执行外部动作 |
|---|---|---|---|---|
| Enterprise Knowledge Copilot | 知识获取、理解、检索、证据组织 | 问题、文档范围、用户权限 | 带引用的知识答案和建议 | 否，默认只读 |
| Enterprise AI Agent Platform | 任务规划、工具调用、流程自动化 | 用户目标、工具权限、知识结论 | 工具执行结果和任务状态 | 是，受控执行 |

推荐集成方式：Agent Platform 需要企业知识时调用 Copilot 的只读检索接口；Copilot 不直接获得修改代码、数据库或工单系统的权限。

## 3. 用户画像

| 用户角色 | 主要痛点 | 典型使用场景 | 期望输出 |
|---|---|---|---|
| 后端研发工程师 | API、配置和服务边界散落；错误码难定位 | “登录接口返回 401 怎么排查？”“Redis 连接池参数在哪里配置？” | 原因排序、排查步骤、代码/配置示例、验证方式、引用版本 |
| 前端研发工程师 | 接口字段、错误响应和兼容规则不清晰 | “订单接口新增字段是否向后兼容？” | 接口定义、请求响应示例、版本差异、调用注意事项 |
| 测试工程师 | 历史缺陷和回归范围难复用 | “支付超时以前出现过吗？需要回归哪些场景？” | 相似 Bug、触发条件、修复方案、回归清单、来源 |
| SRE/运维工程师 | Runbook 分散，故障现场时间紧 | “Redis 连接失败先检查什么？” | 优先级排查树、命令、风险提示、升级条件、Runbook 引用 |
| 产品经理 | 技术限制、业务规则和接口能力难统一理解 | “退款流程支持部分退款吗？” | 规则结论、流程步骤、边界条件、负责人、需求/接口来源 |
| 新员工 | 系统名词、架构、规范和历史背景缺少统一入口 | “这个项目有哪些服务？如何本地启动？” | 学习路径、系统地图、操作步骤、必读文档 |
| 技术负责人 | 方案历史和决策依据难追溯 | “为什么订单服务没有采用事件溯源？” | 决策背景、候选方案、取舍、风险、ADR/方案文档来源 |
| 知识管理员 | 文档重复、过期、权限和索引状态不可见 | 查看知识域覆盖、失败任务、旧版本和访问权限 | 统计、过期提醒、索引状态、审计记录 |

## 4. 核心业务流程

### 企业知识闭环

```mermaid
flowchart LR
  A["文档、API说明、Bug记录、Runbook"] --> B["分类、标签、版本、权限"]
  B --> C["解析 / OCR / 表格 / Chunk / 索引"]
  C --> D["企业知识中心"]
  U["研发、测试、产品、新员工"] --> Q["提出业务问题"]
  Q --> R["意图与知识域路由"]
  R --> P["权限范围内检索"]
  D --> P
  P --> G["结构化答案与可审计引用"]
  G --> V["用户验证与反馈"]
  V -->|"内容过期或缺失"| K["知识管理员更新文档"]
  K --> B
```

其中“反馈与知识修正”是建议新增能力；当前系统已经具备上传、索引、问答、引用和审计链路。

### 示例：“登录接口返回 401 怎么办？”

1. **认证与权限：** 解析当前用户，只计算其允许访问的 Knowledge Space。
2. **意图识别：** 当前 Router 判定为知识查询；新增 Domain Router 判定为“故障排查 + API/Backend”。
3. **知识域选择：** 优先选择 `api-docs`、`backend-docs` 和用户有权限的 `bug-records`。
4. **查询规划：** 保留 `401`、登录接口名和版本号，生成“认证失败、Token 失效、权限不足”等检索变体。
5. **混合召回：** BGE-M3 召回语义相近问题；BM25 精确命中 `401`、接口路径和错误码。
6. **RRF 与重排：** 融合多路排名，再由 BGE Cross Encoder 判断哪些证据真正支持当前故障。
7. **Domain Prompt：** 使用故障排查模板，要求输出问题判断、可能原因、排查顺序、解决办法、验证方式和风险。
8. **结构化答案：** 结论先行，区分“文档确认的事实”和“需要现场验证的假设”。
9. **引用溯源：** 展示文档名、版本、章节、页码、更新时间和原文片段。
10. **闭环反馈：** 用户可标记“已解决、未解决、文档过期、缺少信息”；知识管理员据此补充 Bug 记录或更新文档。此步骤属于新增设计。

### 系统返回示例结构

```text
问题判断
登录请求已到达认证层，401 通常表示身份凭证未通过校验。[1]

可能原因
1. Access Token 过期或签名不一致。[1]
2. 请求未携带规定的 Authorization Header。[2]
3. 当前环境使用了错误的认证服务地址。[3]

建议排查顺序
1. 检查请求 Header 和 Token 有效期……
2. 对照当前 API 版本的认证示例……
3. 查看认证服务日志中的 request_id……

验证方式
- 使用文档中的最小请求示例重试。
- 若仍为 401，按 Runbook 升级给认证服务负责人。

证据
[1] authentication-api.md · v2.4 · 认证失败 · 更新于 2026-07-18
```

系统负责给出有证据的排查建议，不自动认定生产故障根因，也不直接修改环境。

---

# 第二部分：系统架构升级

## 5. 完整目标架构

```mermaid
flowchart TB
  subgraph Users["企业用户"]
    DEV["研发工程师"]
    QA["测试工程师"]
    PM["产品经理"]
    NEW["新员工"]
    ADMIN["知识管理员"]
  end

  subgraph Frontend["Enterprise Knowledge Copilot"]
    KC["企业知识中心"]
    ASK["智能问答"]
    DM["文档与版本管理"]
    LAB["检索实验"]
    GOV["权限与治理"]
  end

  subgraph Service["FastAPI 服务层"]
    AUTH["身份与 RBAC"]
    KS["Knowledge Space Service"]
    IR["现有 Intent Router"]
    DR["新增 Domain Router"]
    POLICY["Route Policy / Retrieval Config"]
  end

  subgraph RAG["现有 RAG Pipeline：保持核心不变"]
    QR["Query Rewrite"]
    DENSE["BGE-M3 Dense Retrieval"]
    BM25["BM25 Keyword Retrieval"]
    RRF["RRF Fusion"]
    RR["BGE Reranker"]
    DP["Domain Prompt"]
    LLM["Qwen3.5 Local Inference"]
    FORMAT["Structured Answer + Citation"]
  end

  subgraph Knowledge["企业知识中心"]
    INGEST["Upload / Metadata / Version"]
    PARSE["Parser / OCR / Table"]
    CHUNK["Domain-aware Chunk Profile"]
    QD["Qdrant"]
    SQL["SQLite；生产演进 PostgreSQL"]
    FILES["原文存储"]
  end

  subgraph Quality["质量与治理"]
    EVAL["RAG Evaluation"]
    AUDIT["Audit / Request ID / Metrics"]
    FEEDBACK["Answer Feedback（新增）"]
  end

  Users --> Frontend
  Frontend --> AUTH
  AUTH --> KS
  KS --> IR
  IR -->|"知识查询"| DR
  IR -->|"文档总结"| POLICY
  IR -->|"普通聊天"| LLM
  DR --> POLICY
  POLICY --> QR
  QR --> DENSE
  QR --> BM25
  DENSE --> RRF
  BM25 --> RRF
  RRF --> RR
  RR --> DP
  DP --> LLM
  LLM --> FORMAT
  FORMAT --> Frontend

  INGEST --> PARSE --> CHUNK
  CHUNK --> QD
  CHUNK --> SQL
  INGEST --> FILES
  KS --> SQL
  AUTH --> SQL
  QD --> DENSE
  SQL --> BM25
  POLICY -->|"授权 space/document IDs"| DENSE
  POLICY -->|"授权 space/document IDs"| BM25
  FORMAT --> AUDIT
  FORMAT --> FEEDBACK
  EVAL --> RAG
```

## 6. 模块解释

| 模块 | 状态 | 职责 | 企业价值 |
|---|---|---|---|
| 企业知识中心 | 新增产品层 | 按知识域展示文档、版本、索引和更新状态 | 从“文件列表”升级为可治理的知识资产 |
| 身份与 RBAC | 当前有基础角色；需扩展 | 认证用户、计算可访问知识域和操作权限 | 防止跨部门或敏感知识泄露 |
| Knowledge Space Service | 新增 | 管理知识域、成员、文档归属和统计 | 缩小检索范围，建立业务所有权 |
| Intent Router | 已实现 | 区分知识查询、文档总结和普通聊天 | 避免所有问题进入同一高成本流程 |
| Domain Router | 新增 | 判断 API、故障、技术方案、产品流程及目标知识域 | 为检索参数和回答模板提供业务上下文 |
| Route Policy | 新增 | 把任务类型映射为 Space、Top-K、改写、候选数和 Prompt | 将散落规则变成可测试配置 |
| RAG Pipeline | 已实现 | Query Rewrite、Hybrid、RRF、Rerank、Generation | 保留当前技术深度与评测资产 |
| Domain Prompt | 新增 | 按问题类型生成结构化答案 | 让结果可行动，而不是泛泛解释 |
| Citation Formatter | 当前有基础；需增强 | 输出文档、章节、页码、版本、更新时间 | 支持审计和过期判断 |
| Evaluation | 已实现；需增加企业题集 | 比较检索、生成、拒答和延迟 | 防止产品改造破坏 RAG 效果 |

### 关键低成本设计

现有 `ChatRequest` 和 `SearchRequest` 已支持 `document_ids`，因此第一阶段无需重写 Retriever：

1. RBAC 计算用户允许访问的 Space。
2. Domain Router 从允许的 Space 中选择目标域。
3. Knowledge Service 将 Space 解析为授权 `document_ids`。
4. 将这些 ID 传给现有 RAG Pipeline。

这样可以复用现有 Qdrant 文档过滤和所有检索、重排、评测逻辑。数据量扩大后再把 `space_id`、`tenant_id` 写入 Qdrant Payload 并建立过滤索引。

---

# 第三部分：新增企业级能力设计

## 7. 多知识域管理：Knowledge Space

### 7.1 为什么企业需要知识域

企业知识并不是一个无边界文件夹。API 文档、故障记录、产品规则和架构方案具有不同负责人、更新周期、权限和检索方式。如果全部混在一个索引中，会出现：

- 产品问题误召回技术实现细节。
- 新员工看到无权限的内部故障或安全文档。
- 同名术语在前后端、产品域含义不同。
- 文档过期后无法找到负责人。
- 很难判断某个业务域的知识是否完整。

Knowledge Space 同时承担检索边界、权限边界、运营统计和内容责任边界。

### 7.2 建议的 Space

| Space | 类型 | 主要内容 | 默认负责人 |
|---|---|---|---|
| `backend-docs` | engineering | 服务架构、配置、数据库、代码规范 | 后端负责人 |
| `frontend-docs` | engineering | 前端架构、组件、构建和发布 | 前端负责人 |
| `api-docs` | api | OpenAPI、接口示例、错误码、版本差异 | API Owner |
| `product-docs` | business | PRD、业务规则、流程、FAQ | 产品负责人 |
| `bug-records` | incident | 缺陷、根因、修复、回归和 Runbook | 测试/SRE 负责人 |
| `onboarding` | public | 系统地图、环境搭建、研发规范 | 研发效能负责人 |

### 7.3 最小数据库设计

```sql
CREATE TABLE knowledge_spaces (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    slug TEXT NOT NULL UNIQUE,
    type TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    visibility TEXT NOT NULL DEFAULT 'restricted',
    status TEXT NOT NULL DEFAULT 'active',
    owner_user_id TEXT NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

ALTER TABLE documents ADD COLUMN space_id TEXT REFERENCES knowledge_spaces(id);
ALTER TABLE documents ADD COLUMN version TEXT;
ALTER TABLE documents ADD COLUMN author TEXT;
ALTER TABLE documents ADD COLUMN source_updated_at TEXT;
ALTER TABLE documents ADD COLUMN tags_json TEXT NOT NULL DEFAULT '[]';
```

`visibility` 建议取值：

- `public`：组织内所有认证用户可读。
- `restricted`：仅被授权角色/用户可读。
- `private`：仅 Space 管理者和显式成员可读。

### 7.4 版本管理设计

第一阶段可复用当前 stable document ID 与增量替换能力，在 `documents` 增加当前版本字段。第二阶段再增加完整版本表：

```sql
CREATE TABLE document_versions (
    id TEXT PRIMARY KEY,
    document_id TEXT NOT NULL REFERENCES documents(id),
    version TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    file_path TEXT NOT NULL,
    author TEXT,
    change_summary TEXT,
    source_updated_at TEXT,
    indexed_at TEXT,
    created_by TEXT NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    UNIQUE(document_id, version)
);
```

检索默认只搜索当前有效版本；引用必须记录命中的 `document_version_id`，避免文档更新后历史回答无法复现。

## 8. Domain Router

### 8.1 输出模型

```json
{
  "task_type": "troubleshooting",
  "domain": "backend",
  "space_ids": ["api-docs", "backend-docs", "bug-records"],
  "confidence": 0.91,
  "reason": "包含 Redis、连接失败和错误现象",
  "retrieval_profile": "troubleshooting_v1",
  "prompt_template": "technical_troubleshooting_v1"
}
```

建议任务类型：

- `api_query`：接口定义、字段、错误码、调用示例。
- `troubleshooting`：异常、日志、连接失败、超时和历史 Bug。
- `technical_solution`：架构、选型、性能与技术方案。
- `product_process`：业务规则、流程、负责人和产品限制。
- `onboarding`：环境搭建、项目介绍、研发规范和学习路径。

### 8.2 分类方式：混合路由

推荐“规则 → 语义 → 本地 LLM 兜底”的三级路由，而不是所有问题都调用 LLM：

1. **高精度规则：** `/api/`、HTTP 状态码、异常栈、错误码、数据库/中间件名等强特征。
2. **语义分类：** 用 BGE-M3 比较问题与各 Domain 描述、示例问题的相似度，复用已有模型。
3. **本地 LLM 兜底：** 当第一、第二名分数接近或需要多域判断时，让 Qwen3.5 输出受 Schema 限制的 JSON。
4. **低置信处理：** 允许多 Space 检索，或让用户选择“API / 故障 / 产品流程”，而不是强行分类。

### 8.3 安全顺序

必须先计算用户允许访问的 Space，再在授权集合中路由。不能先扫描全部 Space 再做权限过滤，否则路由结果、标题或错误提示可能泄露敏感知识域是否存在。

```text
Principal
  → allowed_space_ids
  → Domain Router（只看允许域的描述和示例）
  → selected_space_ids ∩ allowed_space_ids
  → authorized_document_ids
  → existing RAG Pipeline
```

### 8.4 与当前 Router 的关系

当前 Router 保留为第一层：

```text
knowledge_query
  → Domain Router
  → Retrieval Policy
  → RAG

document_summary
  → 权限校验
  → 限定文档摘要

casual_chat
  → 本地 LLM，不访问企业知识库
```

Domain Router 不取代现有 intent classifier；它只细分知识查询的业务类型和知识范围。

## 9. 企业权限体系

### 9.1 RBAC 数据模型

当前 `users.role` 的 `viewer/editor/admin` 可继续作为系统级角色。为了支持不同 Space 的权限，增加：

```sql
CREATE TABLE roles (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL DEFAULT ''
);

CREATE TABLE user_roles (
    user_id TEXT NOT NULL REFERENCES users(id),
    role_id TEXT NOT NULL REFERENCES roles(id),
    PRIMARY KEY (user_id, role_id)
);

CREATE TABLE space_permissions (
    role_id TEXT NOT NULL REFERENCES roles(id),
    space_id TEXT NOT NULL REFERENCES knowledge_spaces(id),
    permission TEXT NOT NULL,
    PRIMARY KEY (role_id, space_id, permission)
);
```

`permission` 建议使用：`read`、`query`、`upload`、`edit`、`manage_members`、`manage_space`。

### 9.2 示例权限矩阵

| 角色 | onboarding | backend/api | product | bug-records | 管理权限 |
|---|---|---|---|---|---|
| 新员工 | 读/问 | 按团队授权 | 读公开规则 | 无或脱敏只读 | 无 |
| 研发 | 读/问 | 读/问/上传 | 读/问 | 读/问 | 无 |
| 测试 | 读/问 | 读/问 | 读/问 | 读/问/上传/编辑 | 无 |
| 产品 | 读/问 | 只读公开 API | 读/问/上传/编辑 | 脱敏只读 | 无 |
| Space Owner | 读/问 | 对所属 Space 全权 | 视授权 | 视授权 | 成员、版本、文档管理 |
| 系统管理员 | 全部 | 全部 | 全部 | 全部 | 系统和审计管理 |

### 9.3 权限执行点

权限不能只隐藏前端按钮，必须在以下位置重复校验：

1. Space 和文档列表接口。
2. 上传、更新、删除、版本切换接口。
3. Chat/Search 的 Space 与 Document Scope。
4. Qdrant/数据库实际检索过滤。
5. Citation 原文读取接口。
6. 会话历史和导出。
7. 缓存 Key、日志查看和评测运行。

当前 API Key 角色与 owner 过滤是基础，不等于完整企业 RBAC。生产身份应接 OIDC/SSO，API Key 仅用于服务间调用或演示。

## 10. 企业级回答模板

### 10.1 技术故障模板

```text
系统角色：企业研发故障知识助手。
只使用授权证据，不把推测写成已确认事实。

必须输出：
1. 问题判断：已知现象和证据能够确认什么。
2. 可能原因：按优先级列出，并标记“已证实/待验证”。
3. 排查步骤：从低风险、低成本检查开始。
4. 解决方案：命令或代码只能来自证据；缺失时明确说明。
5. 验证方式：如何确认恢复，以及需要回归的范围。
6. 风险与升级条件：哪些操作需要负责人审批。
7. 引用：每个事实或操作步骤末尾使用 [n]。
```

### 10.2 API 查询模板

```text
输出顺序：
- 接口用途与适用版本
- Method、Path、认证方式
- 请求参数与必填规则
- 最小请求示例
- 成功响应与常见错误
- 兼容性/弃用提示
- 引用文档、版本、章节和更新时间

禁止根据常识补全不存在的字段。
```

### 10.3 技术方案模板

```text
输出顺序：
- 结论摘要
- 背景与约束
- 候选方案对比
- 推荐方案及理由
- 风险、成本和不确定项
- 验证计划
- ADR/方案文档引用
```

### 10.4 产品流程模板

```text
输出顺序：
- 规则结论
- 前置条件
- 流程步骤
- 参与角色/负责人
- 异常与边界情况
- 生效版本与更新时间
- PRD、流程文档或接口来源
```

### 10.5 模板选择与回退

Domain Router 输出 `prompt_template`。如果置信度不足，使用通用企业知识模板，只输出“结论、依据、待确认项、来源”，避免错误套用故障或流程格式。

---

# 第四部分：RAG 优化保持

## 11. 企业文档处理

### 11.1 现有处理能力保留

| 格式 | 现有处理 | 企业化补充 |
|---|---|---|
| PDF | 文本块阅读顺序、双栏恢复、页眉页脚清洗、低文本页 OCR、原生表格抽取 | XMP/封面版本建议提取、保密级别、文档 Owner、有效期；字段需管理员确认 |
| DOCX | Heading 样式、正文与表格按原顺序解析 | 读取 Core Properties 的作者和修改时间，识别修订状态与模板类型 |
| Markdown | 标题识别、章节切分 | 支持 YAML Front Matter：version、author、updated_at、tags、space、status |
| TXT | 编码回退和纯文本章节识别 | 上传时强制补充 Space、来源、版本和负责人 |

### 11.2 企业元数据

建议每份文档至少具备：

- `space_id`：属于哪个知识域。
- `version`：如 `v2.4`、`2026.07`、Git commit/tag。
- `author` 与 `owner`：谁编写、谁对内容有效性负责。
- `source_updated_at`：原始资料最后更新时间，而非索引时间。
- `effective_from` / `expires_at`：适合制度、API 和流程文档。
- `tags`：服务名、技术栈、业务线、环境、错误码。
- `confidentiality`：public/internal/confidential。
- `status`：draft/active/deprecated/archived。

解析器可以自动建议元数据，但不应把正文中偶然出现的版本号直接当成权威版本。最终值由上传人确认。

### 11.3 索引文本与展示文本分离

用于 Embedding/BM25 的文本可增加：

```text
知识域: api-docs
文档: authentication-api.md
版本: v2.4
标签: login, oauth, 401
章节: 认证失败
正文: ...
```

用于 Citation 的正文保持原文，避免把系统增加的元数据当成文档事实。现有项目已经采用“文件名/章节/页码增强 Embedding，原内容用于引用”的思路，企业元数据可沿用该模式。

## 12. 按业务类型优化 Chunk

### 12.1 Chunk Profile

| 文档类型 | 切分单元 | 必须保留的结构 | 建议元数据 | 目标大小参考 |
|---|---|---|---|---:|
| API 文档 | 单个接口/Operation | Method、Path、参数、示例、响应、错误码 | service、api_version、endpoint、error_code | 800–1200 字符 |
| Bug/故障记录 | “现象—环境—原因—解决—验证”整体 | 日志、错误码、影响版本、回归结论 | service、severity、environment、fixed_version | 1000–1600 字符 |
| 技术方案/ADR | 标题章节或单个决策 | 背景、约束、候选、决策、代价 | system、decision_status、owner、version | 900–1400 字符 |
| 产品流程/PRD | 一条业务规则或一个流程节点 | 前置条件、角色、步骤、异常、状态 | product、process、effective_version | 700–1200 字符 |
| 新人手册 | 一个可独立完成的学习/操作任务 | 目标、步骤、依赖、验证 | team、difficulty、prerequisite | 600–1000 字符 |

这些数值是建议实验范围，不是当前已经验证的最优参数。现有默认值仍为 900/120。

### 12.2 API 文档

- OpenAPI/Markdown 中以一个 Method + Path 为父单元。
- 参数表、认证要求、请求示例、响应和错误码不要跨接口混合。
- 若单接口过长，可创建父 Chunk 保存接口概览，子 Chunk 分为参数、示例和错误。
- BM25 索引必须包含接口路径、字段名、状态码和版本。

### 12.3 Bug 文档

- 不要把“问题现象”和“解决方案”切到不同 Chunk。
- 日志片段与对应解释绑定，代码块不可从中间切断。
- 将环境、影响版本、根因状态、修复版本写入元数据。
- “临时绕过”和“正式修复”必须分字段，避免模型把临时操作当长期方案。

### 12.4 技术方案

- 以 ADR 或章节为父单元，保留背景、约束、选择和后果。
- 对比问题需要同时召回候选方案，不能只留下最终结论。
- 过期或被替代的方案仍可保留，但状态必须为 deprecated，并降低默认召回优先级。

### 12.5 低成本实现方式

在现有 `chunk_sections` 外增加 `ChunkProfile` 配置和少量专用预处理器，不重写底层切块：

```text
document.type / tags
  → select_chunk_profile()
  → build ParsedSection boundaries
  → existing chunk_sections(target_size, overlap)
```

先通过标题和正则识别 API/Bug 结构；只有评测证明不足时再引入模型驱动的结构解析。

## 13. 按问题类型优化 Retrieval

### 13.1 路由策略表

| 任务类型 | 主要召回目标 | Query Rewrite | 建议最终 Top-K | 候选数 | Reranker | 策略重点 |
|---|---|---|---:|---:|---|---|
| API 查询 | 路径、字段、版本、错误码 | exact 问题关闭或保守改写 | 3–4 | ≥30 | 开 | BM25/短语优先，Dense 补语义 |
| 故障排查 | 相似现象、原因、Runbook、历史 Bug | 生成现象/错误码/组件子查询 | 6 | 30–40 | 开或分组重排 | 多来源覆盖、版本和环境过滤 |
| 技术方案 | 背景、候选方案、取舍 | 多查询 | 6–8 | 40 | 开 | 广召回、章节与文档平衡 |
| 产品流程 | 规则、前置条件、异常、负责人 | 适度改写 | 4–6 | ≥30 | 开 | product-docs 权限和有效版本 |
| 新人学习 | 概念、步骤、前置知识 | 多查询 | 4–6 | ≥30 | 开 | onboarding 优先、由浅入深 |

### 13.2 保留现有技术栈

- BGE-M3 继续负责语义召回。
- BM25 继续负责接口、字段、错误码和专有名词。
- RRF 继续融合不同查询和检索器排名。
- BGE Reranker 继续进行二阶段精排。
- 现有相邻块抑制、近重复去重和文档配额继续保留。

### 13.3 低成本策略配置

新增配置表或 YAML，而不是在 Router 中继续堆积条件：

```yaml
api_query:
  top_k: 4
  candidate_limit: 30
  query_rewrite: conservative
  reranker: true
  spaces: [api-docs, backend-docs]

troubleshooting:
  top_k: 6
  candidate_limit: 40
  query_rewrite: multi_query
  reranker: true
  spaces: [bug-records, backend-docs, api-docs]
```

权重不要先凭感觉写死。第一阶段保持现有 RRF；通过企业题集做 Dense-only、BM25-only、RRF、Rerank 消融后，再判断是否需要 Weighted RRF。

## 14. Citation 增强

### 14.1 引用字段

每条引用建议展示：

- Knowledge Space。
- 文档名和文档 ID。
- 文档版本/版本 ID。
- 章节与页码。
- 作者或内容 Owner。
- 原始更新时间与索引时间。
- Chunk ID 和相关性分数（普通用户可隐藏分数）。
- 文档状态：active/deprecated。

### 14.2 API 返回示例

```json
{
  "citation_id": 1,
  "space": "api-docs",
  "document_id": "doc-123",
  "document_name": "authentication-api.md",
  "document_version": "v2.4",
  "heading": "认证失败",
  "page": 12,
  "author": "Identity Team",
  "source_updated_at": "2026-07-18T10:00:00Z",
  "status": "active",
  "chunk_id": "chunk-456"
}
```

### 14.3 可审计性

回答日志应保存当时的 `space_ids`、`document_version_ids`、`chunk_ids`、路由结果、检索参数和 Prompt 模板版本。这样文档更新后仍能复现“当时为什么给出这个答案”。

---

# 第五部分：前端产品升级

## 15. 信息架构

当前前端只有“知识问答、文档与切块、检索实验”三个 Tab。建议低成本升级为：

```text
Enterprise Knowledge Copilot
├── 概览 / 企业知识中心
├── 智能问答
├── 知识域与文档
├── 检索实验
└── 管理与治理（仅管理员）
```

无需先引入复杂路由系统。第一阶段可保留现有单页 Tab 结构，新增组件和接口；待功能稳定后再拆成独立页面。

## 16. 企业知识中心

### 目标

把“有多少文件”升级为“企业有哪些知识域、是否新鲜、是否可用、谁负责”。

### 页面内容

- 总 Knowledge Space 数、有效文档数、总 Chunk 数、最近更新时间。
- 每个 Space 的文档数、Owner、最后更新、索引健康、权限范围。
- 最近更新文档、待处理索引任务、解析警告。
- 过期/Deprecated 文档提示。
- 常用入口：API、故障记录、新人手册、产品流程。

### 业务价值

研发知道去哪里查，管理员知道哪里缺知识，技术负责人能够看到知识是否持续维护。

## 17. 智能问答页面

### 普通用户视图

- 输入问题和可选 Space 范围。
- 显示 Agent 判断的任务类型和知识域，例如“故障排查 · Backend / Bug Records”。
- 输出结构化答案，并把“已确认事实”和“待验证假设”区分展示。
- 引用卡片展示文档、版本、章节、页码、更新时间和状态。
- 新增反馈：已解决、未解决、文档过期、缺少信息。

### 技术模式

- 展示 Query Rewrite。
- 展示候选数、Top-K、命中 Space 和 Router 原因。
- 可展开 Dense、BM25、RRF 和 Rerank 分数。

普通员工默认不需要看算法细节；技术模式作为面试展示和研发调试能力保留。

## 18. 文档管理

### 当前可复用

- 上传、删除、增量更新。
- 后台索引状态。
- Chunk 检查和解析警告。

### 建议新增

- 上传时选择 Knowledge Space、文档类型、版本、作者、标签、保密级别。
- 文档详情显示版本、Owner、更新时间、解析质量和引用次数。
- “上传新版本”替代直接覆盖，并填写变更摘要。
- 管理 active/deprecated/archived 状态。
- 权限不足时不显示文档标题和 Chunk。

## 19. 检索实验

现有 Search API 已返回 semantic、keyword、rerank 和 final score，可先按阶段标签展示同一结果。若要真正看到四个独立排名，需要新增 Debug Search 响应：

```json
{
  "query_rewrites": [],
  "dense_ranking": [],
  "bm25_ranking": [],
  "rrf_ranking": [],
  "rerank_ranking": [],
  "final_results": []
}
```

页面建议：

- 四列或四个 Tab 对比 Dense、BM25、RRF、Rerank。
- 每条结果显示 Rank 变化、Space、文档版本和证据锚点。
- 可切换任务类型和 Top-K，但管理员才能运行大规模实验。
- 关联 Evaluation 报告，避免只看单个问题。

## 20. 管理与治理

- Space 创建、Owner、描述和默认路由词。
- 角色与 Space 权限矩阵。
- 解析失败、后台任务和模型健康。
- 文档过期、无 Owner、长期未命中文档。
- 审计日志、评测结果和回答反馈。

该页面是企业价值的重要体现，但应最后实现；先保证 Space、权限和问答链路稳定。

---

# 第六部分：代码改造方案

## 21. 当前结构判断

现有正式后端已经按 `api / rag / agent / evaluation / database / workers / observability` 分层，RAG 内部职责清晰，不需要大规模重构。当前主要缺口是：

- `documents` 没有 Space、版本、作者、标签和状态等企业元数据。
- Router 只有三意图和查询复杂度路由，没有业务 Domain。
- 权限是 user owner 隔离和系统级 API Key 角色，没有 Space RBAC。
- Prompt 只有通用知识问答和文档总结，没有领域模板。
- 前端仍是单文件页面和三个功能 Tab，缺少知识资产视角。

## 22. 建议新增目录

```text
backend/
├── knowledge/                      # 新增：知识域与文档治理
│   ├── __init__.py
│   ├── models.py                   # Space、文档元数据 DTO
│   ├── repository.py               # SQLite 访问
│   ├── service.py                  # Space、版本、统计
│   └── metadata.py                 # 元数据校验与索引文本构造
│
├── agent/
│   ├── router.py                   # 保留：三意图 Router
│   ├── intent_classifier.py        # 保留：查询复杂度规划
│   ├── domain_router.py            # 新增：业务域/任务类型分类
│   ├── route_policy.py             # 新增：检索配置策略
│   └── workflow.py                 # 小改：知识查询前接 Domain Router
│
├── permission/                     # 新增：Knowledge Space RBAC
│   ├── __init__.py
│   ├── models.py
│   ├── service.py
│   └── dependencies.py
│
├── domain/                         # 新增：业务配置，而非底层 RAG
│   ├── taxonomy.yaml               # Space/Domain 定义与示例
│   ├── retrieval_profiles.yaml     # Top-K、候选、改写与重排策略
│   ├── chunk_profiles.yaml         # 文档类型切块策略
│   └── prompts/                    # 领域 Prompt 模板
│       ├── api_query.md
│       ├── troubleshooting.md
│       ├── technical_solution.md
│       └── product_process.md
│
└── api/routers/
    ├── knowledge_spaces.py         # 新增
    ├── permissions.py              # 新增
    ├── feedback.py                 # 第二阶段新增
    └── documents.py                # 小改：元数据与版本

app/
├── page.tsx                        # 保留壳层和 Tab 状态
├── features/
│   ├── knowledge-center/           # 新增概览
│   ├── copilot/                    # 从当前聊天区域抽取
│   ├── documents/                  # 从当前文档区域抽取并扩展元数据
│   ├── retrieval-lab/              # 从当前检索区域抽取
│   └── governance/                 # 后续权限与治理
├── components/                     # 通用卡片、表格、引用、Badge
└── lib/
    ├── api.ts                      # 统一 API 调用
    └── types.ts                    # 前端 DTO
```

这是增量拆分建议，不要求第一轮一次性移动全部 `page.tsx`。新增页面先以组件方式接入，旧代码在测试通过后逐步抽取。

## 23. 数据库迁移

建议按三个小迁移执行：

1. **Migration 001：** `knowledge_spaces`，并为现有文档补默认 `ai-expert` Space。
2. **Migration 002：** 增加文档版本、作者、更新时间、标签、状态字段；不改变当前 stable ID。
3. **Migration 003：** `roles/user_roles/space_permissions`，把现有 viewer/editor/admin 映射为默认权限。

每次迁移都要保持旧 API 可用；没有 `space_id` 的历史文档进入默认 Space。

## 24. 接口设计

### Knowledge Space

| 方法 | 接口 | 作用 |
|---|---|---|
| GET | `/api/knowledge-spaces` | 返回当前用户可见 Space 与统计 |
| POST | `/api/knowledge-spaces` | 创建 Space，仅管理员/Owner |
| GET | `/api/knowledge-spaces/{id}` | Space 详情、Owner 和文档统计 |
| PATCH | `/api/knowledge-spaces/{id}` | 修改描述、状态和路由配置 |
| DELETE | `/api/knowledge-spaces/{id}` | 归档 Space，默认不物理删除 |
| GET | `/api/knowledge-spaces/{id}/documents` | 列出授权文档 |

### 文档与版本

| 方法 | 接口 | 作用 |
|---|---|---|
| POST | `/api/knowledge-spaces/{id}/documents` | 带元数据上传，复用后台索引 |
| POST | `/api/documents/{id}/versions` | 上传新版本，复用稳定文档 ID 思路 |
| GET | `/api/documents/{id}/versions` | 查看版本历史 |
| PATCH | `/api/documents/{id}/metadata` | 标签、Owner、状态和有效期 |

### 权限

| 方法 | 接口 | 作用 |
|---|---|---|
| GET | `/api/knowledge-spaces/{id}/permissions` | 查看 Space 权限矩阵 |
| PUT | `/api/knowledge-spaces/{id}/permissions` | 更新角色权限 |
| GET | `/api/users/me/knowledge-spaces` | 当前用户可见/可写 Space |

### Chat 与 Search

保留现有接口，只扩展可选字段和响应：

```json
{
  "question": "登录接口返回401怎么办？",
  "space_ids": ["api-docs", "bug-records"],
  "document_ids": null,
  "debug": false
}
```

响应增加：`domain_route`、`knowledge_spaces`、`answer_template` 和增强 citations。服务器必须忽略用户传入的未授权 Space。

新增 `/api/search/debug` 仅供 editor/admin 查看分阶段排名，普通用户仍使用现有 `/api/search`。

### 反馈

第二阶段增加：

- `POST /api/answers/{message_id}/feedback`
- 类型：resolved/unresolved/outdated/missing_knowledge/incorrect_citation。
- 反馈进入知识治理列表，不自动修改知识库。

## 25. 最小改造路径

### Phase 1：产品定位与知识域（低成本、最高价值）

- 新增 `knowledge_spaces` 和 `documents.space_id`。
- 新增 Knowledge Space API。
- 上传表单增加 Space、版本、作者和标签。
- 在 Workflow 中将 Space 解析为 `document_ids` 后调用现有 Pipeline。
- 前端增加知识中心概览和 Space 选择。

### Phase 2：Domain Router 与回答模板

- 新增规则 + BGE 语义 Domain Router。
- 新增 route policy YAML 和四类 Prompt。
- Chat 响应返回 domain、reason 和模板。
- 建立企业场景评测集，至少覆盖 API、故障、方案、流程。

### Phase 3：RBAC 与审计增强

- 增加 Space Permission 表和依赖。
- 所有列表、检索、引用、版本接口做权限回归测试。
- 审计记录 Space、版本、路由和 Prompt 版本。

### Phase 4：版本、反馈与检索实验

- 完整 document_versions、反馈闭环和过期治理。
- Debug Search 返回 Dense/BM25/RRF/Rerank 独立排名。
- 评测页面按 Domain 展示 Recall、MRR、UAR 和延迟。

## 26. 测试策略

| 模块 | 必测内容 |
|---|---|
| Knowledge Space | 创建、归档、默认 Space、文档归属、统计 |
| Domain Router | 分类准确率、低置信回退、多域问题、专有名词 |
| RBAC | 列表越权、检索越权、引用越权、缓存隔离、历史会话越权 |
| Chunk Profile | API 完整性、Bug 原因/方案不被拆开、代码块和表格完整 |
| Retrieval Policy | 各 Domain Recall@K、MRR、延迟和消融实验 |
| Prompt Template | 结构完整、无证据拒答、待验证项、不生成虚构命令 |
| Version/Citation | 旧回答可复现、更新后默认命中新版本、deprecated 提示 |
| 前端 | Space 权限可见性、路由解释、引用字段和移动端布局 |

---

# 第七部分：AI 应用开发岗位简历版本

## 项目名称

**Enterprise Knowledge Copilot：企业研发知识智能助手**

## 技术栈

Python、FastAPI、React、TypeScript、SQLite、Qdrant、PyMuPDF、RapidOCR、BGE-M3、BM25、Hybrid Retrieval、RRF、BGE-reranker-v2-m3、Qwen3.5-2B、llama.cpp、Docker Compose、Cloudflare Workers/Tunnel、Pytest。

## 四条 Bullet

- **企业业务场景：** 面向研发、测试、产品和新人构建企业研发知识助手，将 PDF、DOCX、Markdown、TXT 技术资料统一解析为带章节、页码和表格结构的知识单元，支持扫描 PDF OCR、文档增量更新和可追溯问答，解决技术资料分散、API 难查和历史经验难复用问题。
- **RAG 技术深度：** 使用 BGE-M3 1024 维 Dense Retrieval 与中文 BM25 双路召回，通过 RRF、BGE Cross Encoder 二阶段重排、Query Rewrite、自适应 Top-K、相邻块抑制和跨文档平衡优化检索；104 题全量同 Top-3 下 Recall、Precision、MRR 分别提升 **5.22、2.19、5.49 个百分点**。
- **Agent 与业务路由：** 设计可解释的受控 Router Agent，将请求分流为知识查询、限定文档总结和普通聊天，并依据 exact、factual、comparison、multi-hop、broad 路由调整候选数、Top-K 和查询改写；本地 Qwen3.5 仅基于授权证据生成答案，通过拒答和逐段 Citation 降低幻觉。
- **工程化能力：** 基于 FastAPI 实现用户/会话持久化、角色 API Key、文档与向量按用户隔离、稳定 ID 增量索引、后台任务、审计日志、Request ID、Prometheus 兼容指标和 104 题评测流水线，并支持 Docker Compose 与 Cloudflare 混合部署。

## 简历真实性说明

Knowledge Space、业务 Domain Router、Space RBAC、完整版本管理和领域回答模板属于本方案的下一阶段，尚未完成前不要写入“已实现”Bullet。当前简历使用的 Router、角色、用户隔离、增量索引和评测均已有代码与测试支持。

## 项目组合表达

```text
Enterprise Knowledge Copilot
  负责知识获取、权限范围检索、证据理解和引用输出
                   ↓ 知识服务 API
Enterprise AI Agent Platform
  负责任务规划、工具调用、流程执行和结果回写
```

面试表达：第一个项目证明 RAG、知识治理和可信生成能力；第二个项目证明 Agent 编排、工具安全与业务自动化能力。两者组合成“先获得可靠知识，再执行受控任务”的企业 AI 应用架构。

