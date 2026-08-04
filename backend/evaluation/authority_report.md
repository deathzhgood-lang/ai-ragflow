# 权威知识库在线检索专项评测

- 运行 ID：`authority-20260803-040549-ebc86e9f`
- 评测时间：2026-08-02T20:05:49.204921+00:00
- 数据集：`C:\Users\SZH\Documents\ragagent\backend\evaluation\datasets\ai_authority_eval_v1.json`
- 运行档位：`optimized-reranker-top10-regression`
- 检索模式：Adaptive route + Dense + BM25 + RRF + Reranker
- 重排器：开启
- 问题数：1
- 在线知识库文档数：32
- Top-K：10

## 总体指标

| 指标 | 结果 |
|---|---:|
| Source Recall@10 | 0.2500 |
| Source Precision@10 | 0.3000 |
| MRR | 1.0000 |
| Anchor Recall@10 | 0.0000 |
| 全来源命中率 | 0.0000 |
| 平均检索延迟 | 57727.00 ms |
| P95 检索延迟 | 57727.00 ms |

## 分领域指标

| 领域 | 数量 | Recall@10 | MRR | Anchor Recall@10 | 平均延迟(ms) |
|---|---:|---:|---:|---:|---:|
| AI工程技术栈 | 1 | 0.2500 | 1.0000 | 0.0000 | 57727.00 |

## 未完全命中的案例

- `authority-024` 在一个企业级AI应用中，FastAPI、Qdrant、PyTorch 和 MLflow 可以分别承担什么职责？  缺失来源：fastapi_official_readme_FastAPI_Official_README.md, pytorch_official_readme_PyTorch_Official_README.md, qdrant_official_readme_Qdrant_Official_README.md

## 低排序或证据锚点不足案例

- `authority-024` MRR=1.0000，Anchor Recall=0.0000：在一个企业级AI应用中，FastAPI、Qdrant、PyTorch 和 MLflow 可以分别承担什么职责？

## 指标口径

- Source Recall@10：Top-10 覆盖标注权威来源的比例。
- Source Precision@10：Top-10 结果中来自标注权威来源的切块比例。
- MRR：第一条标注权威来源结果排名的倒数。
- Anchor Recall@10：Top-10 正文覆盖标注证据短语的比例。
- 本报告只测当前在线索引的检索效果，不调用本地生成模型，因此可将检索问题与生成问题分开定位。
