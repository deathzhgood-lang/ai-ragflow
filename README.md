# Enterprise Knowledge Copilot

<p align="center">
  <strong>面向企业研发团队的本地化知识管理、可信检索与 AI 辅助决策平台</strong>
</p>

<p align="center">
  <img alt="Python" src="https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white">
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-Service-009688?logo=fastapi&logoColor=white">
  <img alt="React" src="https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=111827">
  <img alt="Qdrant" src="https://img.shields.io/badge/Qdrant-Vector_DB-DC244C">
  <img alt="Local LLM" src="https://img.shields.io/badge/LLM-Qwen3.5_Local-6366F1">
  <img alt="Tests" src="https://img.shields.io/badge/Tests-72_Passed-22C55E">
</p>

![企业知识中心](public/screenshots/knowledge-center.png)

Enterprise Knowledge Copilot 不是“上传文件后调用大模型”的单页 Demo。它围绕企业研发知识的完整生命周期设计：文档解析、知识域治理、租户权限、混合检索、二阶段重排、可审计引用、效果评测以及外部 Agent 接入均在同一套工程链路中闭环。

## 项目数据

| 知识域 | 文档 | 语义切块 | 综合评测集 | 自动化测试 |
|---:|---:|---:|---:|---:|
| 7 | 78 | 1,978 | 104 题 | 后端 69 + 前端 3 |

> 上述知识库规模来自当前本地演示实例；评测指标来自仓库内可复现的数据集和实验配置，不代表线上 SLA。

## 为什么它不只是普通 RAG

| 工程问题 | 本项目方案 |
|---|---|
| 企业资料类型复杂 | PDF、DOCX、Markdown、TXT；扫描 PDF OCR；表格结构与标题层级保留 |
| 语义召回遗漏专有名词 | BGE-M3 Dense 与 BM25 双路召回，使用 RRF 融合不同分数空间 |
| 首轮召回排序不够精确 | BGE Cross Encoder Reranker 二阶段精排 |
| 不同问题需要不同证据量 | Router 判断事实、比较、多跳、总结等类型，自适应选择 Top-K |
| 回答不可核验 | Citation 返回文档、章节、页码、版本、更新时间和原文切块 |
| 多团队知识可能越权 | tenant、用户角色和 Knowledge Space ACL 在检索前共同过滤 |
| 优化效果只能凭感觉 | 版本化数据集、baseline/optimized 对照实验和 Recall、Precision、MRR 指标 |
| 外部 Agent 难复用知识 | 独立 Service API、稳定 Citation Contract、Request-ID 与错误模型 |

## 系统架构

```mermaid
flowchart TB
    U["研发 / 测试 / 产品 / 新员工"] --> WEB["React 19 Web Console"]
    EXT["DevFlow Agent / 受信服务"] --> SVC["Knowledge Service API :8100"]
    WEB --> API["FastAPI Application :8000"]

    API --> AUTH["会话认证 · tenant · RBAC · Knowledge Space ACL"]
    API --> DOC["Document Pipeline"]
    API --> ROUTER["Domain Router"]

    DOC --> PARSE["PDF / DOCX / MD / TXT\nOCR · 表格 · 标题结构"]
    PARSE --> CHUNK["标题感知 Chunk\n版本与来源元数据"]
    CHUNK --> EMB["BGE-M3 Embedding"]
    EMB --> QD["Qdrant"]
    CHUNK --> BMIDX["BM25 Index"]

    ROUTER --> ACL["授权知识域过滤"]
    ACL --> REWRITE["Query Rewrite"]
    REWRITE --> DENSE["Dense Retrieval"]
    REWRITE --> BM25["BM25 Retrieval"]
    DENSE --> RRF["RRF Fusion"]
    BM25 --> RRF
    RRF --> RERANK["BGE Reranker"]
    RERANK --> PROMPT["Domain Prompt · Evidence Guard"]
    PROMPT --> LLM["Qwen3.5-2B · llama.cpp"]
    LLM --> CITE["结构化回答 · Citation · 拒答"]

    QD --> DENSE
    BMIDX --> BM25
    SVC --> ACL
    API --> OBS["日志 · 指标 · Audit Log"]
    API --> EVAL["RAG Evaluation"]
```

完整模块说明见 [系统架构](docs/ARCHITECTURE.md)。

## 检索链路可视化

![检索实验](public/screenshots/retrieval-lab.png)

检索实验页会同时展示语义分数、关键词分数、RRF 融合结果与 Cross Encoder 重排分数，便于定位“未召回”与“召回但排序靠后”两类问题。

## 核心技术栈

- **文档工程：** PyMuPDF、python-docx、RapidOCR、ONNX Runtime、表格结构识别、标题感知 Chunk
- **检索系统：** BGE-M3、Qdrant、BM25、RRF、BGE-reranker-v2-m3、自适应 Top-K
- **生成与 Agent：** Qwen3.5-2B GGUF、llama.cpp、Query Rewrite、Domain Router、证据约束生成
- **服务工程：** Python、FastAPI、Pydantic、SQLite、后台索引任务、结构化日志、Prometheus 指标
- **权限安全：** HttpOnly Session、scrypt、tenant 隔离、RBAC、Knowledge Space ACL、审计日志
- **前端部署：** React 19、Next.js 16、TypeScript、Vinext、Docker Compose、Cloudflare Worker/Tunnel

## 可复现评测结果

在同一 104 题评测集、统一 Top-3 口径下：

| 指标 | Baseline | Optimized | 变化 |
|---|---:|---:|---:|
| Recall@3 | 0.5915 | 0.6437 | **+5.22 pp** |
| Precision@3 | 0.3810 | 0.4029 | **+2.19 pp** |
| MRR | 0.7363 | 0.7912 | **+5.49 pp** |

CPU Reranker 独立基准中，将最终 passage 从 6 条缩减为 4 条：

| 指标 | Top-6 | Top-4 | 变化 |
|---|---:|---:|---:|
| 平均重排耗时 | 9,170 ms | 7,037 ms | **-23.3%** |
| P95 重排耗时 | 10,756 ms | 7,989 ms | **-25.7%** |

系统最终没有固定使用 Top-4，而是根据问题复杂度保留 3、4 或 6 条证据，在延迟与多文档覆盖之间折中。实验限制、指标定义和运行方法见 [评测说明](docs/EVALUATION.md)。

## 快速启动

### 1. 准备环境

- Windows 10/11
- Python 3.11+
- Node.js 22+
- 本地 Qwen GGUF 与 BGE 模型
- 默认将模型、向量库和运行日志放在 `D:\ragagent-runtime`，避免占用系统盘

首次安装：

```powershell
D:\ragagent-runtime\.venv\Scripts\python.exe -m pip install -r backend\requirements-dev.txt
powershell -ExecutionPolicy Bypass -File backend\download-models.ps1
```

### 2. 一键启动

```powershell
powershell -ExecutionPolicy Bypass -File .\start-demo.ps1
```

启动后访问：

- Web Console: <http://localhost:3000>
- FastAPI Swagger: <http://127.0.0.1:8000/docs>
- Agent Knowledge API: <http://127.0.0.1:8100/docs>
- Local LLM Health: <http://127.0.0.1:8081/health>

首次冷启动会加载 Qwen、BGE-M3 和 Reranker，通常需要 1–3 分钟。仓库不包含默认密码、模型文件、原始知识库、Service Token 或任何 `.env`。

停止服务：

```powershell
powershell -ExecutionPolicy Bypass -File .\stop-demo.ps1
```

更完整的演示路径见 [演示指南](docs/DEMO.md)。

## 主要接口

| 接口 | 用途 |
|---|---|
| `GET /api/health` | 主服务与模型组件健康状态 |
| `POST /api/auth/login` | 企业账号登录 |
| `POST /api/documents/background` | 后台解析、OCR、切块和索引 |
| `GET/POST /api/knowledge-spaces` | 知识域管理 |
| `POST /api/search` | 展示 Dense、BM25、RRF 与 Rerank 结果 |
| `POST /api/chat` | Router + RAG + Citation 问答 |
| `POST /api/evaluation/run` | 运行版本化评测实验 |
| `POST /api/v1/retrieval/query` | 面向外部 Agent 的认证检索接口 |
| `GET /metrics` | Prometheus 兼容指标 |

外部 Agent 接入规范见 [DevFlow 联调说明](docs/DEVFLOW_INTEGRATION.md)。

## 测试

```powershell
# 后端
D:\ragagent-runtime\.venv\Scripts\python.exe -m pytest backend\tests -q -p no:cacheprovider

# 前端构建与页面测试
pnpm test

# 104 题 RAG 评测
D:\ragagent-runtime\.venv\Scripts\python.exe -m backend.evaluation.run_eval `
  --config backend\evaluation\config.yaml
```

当前验证结果：后端 **69 passed**，前端 **3 passed**。

## 目录结构

```text
app/                    React 管理台与智能问答界面
backend/api/            FastAPI 路由、认证入口与依赖
backend/auth/           企业账号、会话与邀请机制
backend/rag/            解析、切块、向量、检索、重排与生成
backend/agent/          Domain Router 与受控工作流
backend/knowledge/      Knowledge Space 与权限边界
backend/evaluation/     数据集、指标、实验流水线与报告
backend/service_api/    外部 Agent 检索服务
backend/database/       用户、会话、文档、任务与审计持久化
backend/observability/  结构化日志与运行指标
delivery/               跨电脑联调契约与脱敏客户端
sample_docs/            可公开的企业研发场景演示知识
docs/                   架构、评测、演示与联调说明
```

## 工程边界

- 当前演示部署为单机 SQLite 与本地 Qdrant；水平扩展时应替换为 PostgreSQL、独立 Qdrant 和分布式任务队列。
- 本地模型优先保证离线可运行与数据不出域，不承诺等同大型云模型的复杂推理能力。
- 跨公网部署必须增加 TLS、访问控制、密钥托管、限流、备份恢复和压测验收。
- 公开仓库只包含脱敏演示知识和可复现评测材料，不包含真实企业数据。
