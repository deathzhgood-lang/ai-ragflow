---
title: MLflow 评测与可观测性实战指南
kb_id: ai-runbook-mlflow-evaluation
version: 2026.08
updated: 2026-08-04
domain: AI应用开发/评测运维
tags: [MLflow, Tracking, Experiment, Run, Artifact, GenAI Evaluation, Trace, Scorer]
aliases: [MLflow如何配置, RAG实验怎么记录, LLM如何评测, MLflow Tracking, GenAI可观测性]
status: verified
---

# MLflow 评测与可观测性实战指南

> 检索摘要：覆盖 Tracking Server、RAG 参数和指标记录、GenAI Evaluation、Tracing、上线门禁与故障排查。

## 本文索引

1. 快速执行清单
2. 启动 Tracking Server
3. 记录 RAG 实验
4. GenAI 评测
5. Tracing 与线上闭环
6. 安全和数据治理
7. 故障排查与验收
8. 权威来源

## 快速执行清单

1. 为项目建立独立 Experiment；每次运行记录 Git/代码版本、数据集版本、模型、chunk、top_k、reranker 和 Prompt 配置。
2. 本地 Tracking 使用 SQL 后端和独立 artifact 目录；生产服务增加鉴权、TLS、备份和权限，不直接暴露匿名 UI。
3. 每个 Run 记录 Recall@K、MRR、引用准确率、答案完整性、拒答率、P50/P95 延迟和失败率，并上传逐题 JSON、报告和错误案例。
4. GenAI 使用 `mlflow.genai.evaluate()` 与 Scorer；经典 ML 使用 `mlflow.models.evaluate()` 与 EvaluationMetric，两套对象不能混用。
5. 将请求、检索、重排、Prompt、模型输出和耗时关联为 Trace；生产低分和用户反馈回流为回归集。
6. 设置上线门禁：核心指标不得低于基线、拒答/安全不得回退、P95 与错误率在预算内；不满足则阻止发布。

## 2. 启动 Tracking Server

```bash
pip install -U mlflow
mlflow server \
  --backend-store-uri sqlite:///mlflow.db \
  --default-artifact-root ./mlartifacts \
  --host 127.0.0.1 \
  --port 5000
```

SQLite 适合本地和小规模演示；并发生产环境根据官方支持选择可靠 SQL 后端和对象存储。评测数据集功能要求 SQL Tracking Backend，不能仅使用 FileStore。应用侧设置 `MLFLOW_TRACKING_URI` 并验证可连接。

## 3. 记录 RAG 实验

```python
import json
import mlflow

mlflow.set_tracking_uri("http://127.0.0.1:5000")
mlflow.set_experiment("ai-expert-rag")

with mlflow.start_run(run_name="optimized-rerank"):
    mlflow.log_params({
        "dataset_version": "ai_rag_eval_v2",
        "chunk_size": 800,
        "chunk_overlap": 120,
        "top_k": 6,
        "reranker": "BAAI/bge-reranker-v2-m3",
    })
    mlflow.log_metrics({
        "retrieval_recall_at_5": 0.82,
        "mrr": 0.76,
        "p95_latency_ms": 3200,
    })
    mlflow.log_artifact("evaluation/results/latest.json")
```

示例指标不是本项目结论。只有运行真实评测后才能填写简历数据。Run 必须能回答“哪段代码、哪份数据、哪组参数、得到什么逐题结果”。

## 4. GenAI 评测

MLflow 当前将经典 ML Evaluation 与 GenAI Evaluation 区分。GenAI 数据包含 inputs 与 expectations，`predict_fn` 的参数名应与 inputs 对应：

```python
import mlflow
from mlflow.genai.scorers import Correctness, RelevanceToQuery, Safety

eval_data = [{
    "inputs": {"question": "RRF 的作用是什么？"},
    "expectations": {"expected_response": "融合多个检索排序。"},
}]

results = mlflow.genai.evaluate(
    data=eval_data,
    predict_fn=rag_app,
    scorers=[Correctness(), RelevanceToQuery(), Safety()],
)
```

LLM Judge 会带来成本、延迟和偏差。先用领域专家标注一批样本，检查 Judge 与人工一致性；事实型指标尽量使用可复现代码指标。

## 5. Tracing 与线上闭环

一个 RAG Trace 至少包含 request_id/user/tenant、问题、路由、改写、检索 chunk/score、重排、最终证据、Prompt 版本、模型、token、输出、引用、各阶段耗时和错误。敏感正文可存哈希或脱敏摘要。

持续改进闭环：生产 Trace 与用户反馈 → 筛选失败样本 → 专家给标准答案/期望来源 → 进入版本化评测集 → 新版本离线评测 → 达标后灰度 → 继续监控。线上反馈不能未经审核直接成为训练或标准答案。

## 6. 安全和数据治理

- Tracking UI 和 Artifact 可能包含 Prompt、文档、答案与用户信息，按生产数据同等级保护。
- 设置认证授权、HTTPS、网络隔离、保留期限和审计；不同团队/租户限制 Experiment 与 Artifact 访问。
- Secret 不写 Param、Tag、Trace 或 Artifact；记录密钥版本而不是密钥值。
- 数据集保存许可、来源、脱敏状态和版本；删除请求要能定位相关 Trace/Artifact。

## 7. 故障排查与验收

- UI 有 Run 但没有 Artifact：检查 artifact root、权限和服务端/客户端路径理解。
- 不同实验无法公平比较：数据集、代码、Prompt 或模型版本未固定。
- `mlflow.genai.evaluate` 类型报错：混用了经典 `EvaluationMetric` 和 GenAI `Scorer`。
- 指标提升但线上变差：测试集不代表真实分布、Judge 未校准或延迟/拒答回退。
- SQLite 锁冲突：并发超出本地方案能力，迁移到适合的 SQL 后端。

验收包括：重启后 Run/Artifact 可读、逐题结果可追溯、同配置可复现、指标门禁可自动失败、敏感字段检查通过、备份可恢复。

## 8. 权威来源

- MLflow Tracking：https://mlflow.org/docs/latest/tracking
- MLflow GenAI Evaluation：https://mlflow.org/docs/latest/genai/eval-monitor/running-evaluation/eval-examples/
- MLflow GenAI Overview：https://www.mlflow.org/docs/latest/genai/overview/
- MLflow Evaluation Datasets：https://mlflow.org/docs/latest/genai/datasets/

