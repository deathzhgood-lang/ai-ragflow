---
doc_id: QUALITY-EVAL-001
title: RAG质量评测与发布门槛
version: 1.0
status: trial
owner: AI 质量组
updated_at: 2026-08-06
knowledge_space: product
tags: [RAG评测, Recall, MRR, 引用, 延迟]
document_classification: internal-planning
---

# RAG 质量评测与发布门槛

## 1. 测试集

每个正式知识空间至少维护 50 条领域问题，覆盖事实查询、概念解释、比较、多跳、总结、表格/OCR、无答案拒答和易误召回。问题记录标准答案、来源文档、预期片段和关键词。

## 2. 检索指标

- Recall@K：预期相关片段是否进入前 K 个结果。
- Precision@K：前 K 个结果中相关片段的比例。
- MRR：首个相关结果排名倒数的平均值，反映相关证据是否排在前面。

## 3. 生成指标

评估关键词覆盖、答案完整度、事实一致性和引用准确率。拒答集单独统计 unsupported answer rate，模型在没有证据时编造答案视为严重缺陷。

## 4. 性能指标

记录端到端 P50、P95 响应时间，并拆分查询改写、Embedding、Dense、BM25、RRF、Rerank 和生成阶段。冷启动结果与模型已预热结果分别报告。

## 5. 发布门槛

当前试行门槛：Recall@5 不低于 0.85，MRR 不低于 0.75，引用准确率不低于 0.95，无答案问题的错误作答率不高于 0.05。任何参数优化都要与同一测试集基线对比，并保留配置和原始结果。

## 6. 失败处理

未达标时先按文档解析、切分、召回、排序、生成和引用六个阶段归因。不能只调整 Prompt，也不能只报告最好的一次运行。

