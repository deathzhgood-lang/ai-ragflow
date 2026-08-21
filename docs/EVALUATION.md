# RAG 评测说明

## 1. 评测目的

项目不使用单个示例问题证明效果，而是通过版本化数据集比较不同检索配置。主评测集 `ai_rag_eval_v2.json` 包含 104 题，覆盖：

- 基础事实查询；
- 概念解释；
- 多文档比较；
- 多跳推理；
- 长文档总结；
- 表格与 OCR；
- 无答案拒答；
- 容易误召回的问题。

另有 24 题权威资料集，用于检查官方文档与标准材料的来源召回情况。

## 2. 指标

| 类型 | 指标 | 含义 |
|---|---|---|
| Retrieval | Recall@K | 标准证据中有多少被前 K 条结果覆盖 |
| Retrieval | Precision@K | 前 K 条结果中命中标准证据的比例 |
| Retrieval | MRR | 第一条相关证据排名的倒数均值 |
| Generation | Keyword Coverage | 必需概念在回答中的覆盖比例 |
| Generation | Citation Accuracy | 回答引用是否指向标注证据 |
| Generation | Answer Completeness | 标准答案知识单元的覆盖比例 |
| Rejection | Unsupported Answer Rate | 无答案题中仍继续作答的比例，越低越好 |
| Performance | Average / P95 Latency | 平均与尾部响应时间 |

## 3. 公平对照结果

为了避免不同 Top-K 造成 Precision 不可比，baseline 和 optimized 统一按 Top-3 重算：

| 指标 | Baseline | Optimized | 变化 |
|---|---:|---:|---:|
| Recall@3 | 0.5915 | 0.6437 | +5.22 pp |
| Precision@3 | 0.3810 | 0.4029 | +2.19 pp |
| MRR | 0.7363 | 0.7912 | +5.49 pp |

这组结果表示端到端配置收益，不能把全部提升单独归因于某一个参数。

## 4. Reranker 性能实验

CPU 环境、同一批问题和候选文本下：

| 指标 | 6 passages | 4 passages | 变化 |
|---|---:|---:|---:|
| 平均重排耗时 | 9,170.28 ms | 7,036.78 ms | -23.3% |
| P95 重排耗时 | 10,755.52 ms | 7,989.19 ms | -25.7% |
| Precision@K | 0.2778 | 0.3324 | +5.46 pp |
| MRR | 0.7956 | 0.7912 | -0.44 pp |

固定 Top-4 会损失部分复杂问题的证据覆盖，因此运行策略最终调整为：精确定义题 3 条、普通事实题 4 条、比较/多跳/总结题 6 条。

## 5. 权威资料评测

24 题资料集的当前检索结果：

- Source Recall@5：92.71%；
- Precision@5：53.33%；
- MRR：85.42%；
- 全来源命中率：91.67%。

该结果只说明当前资料集和索引快照的表现，不应扩展为所有业务问题的准确率。

## 6. 运行方法

```powershell
D:\ragagent-runtime\.venv\Scripts\python.exe `
  -m backend.evaluation.run_eval `
  --config backend\evaluation\config.yaml
```

配置文件支持 `chunk_size`、`chunk_overlap`、`top_k`、`embedding_model`、`reranker_enable` 和 `reranker_top_n`。每次运行保存 JSON 明细与 Markdown 快照，便于复现错误案例。

## 7. 面试展示建议

先说明数据集类别与指标口径，再展示 baseline/optimized 差异，最后解释质量、延迟和上下文数量之间的取舍。不要只报提升百分比，也不要将离线测试直接描述为生产准确率。
