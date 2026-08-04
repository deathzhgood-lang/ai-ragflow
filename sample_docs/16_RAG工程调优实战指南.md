---
title: RAG 工程调优实战指南
kb_id: ai-runbook-rag-engineering
version: 2026.08
updated: 2026-08-04
domain: AI应用开发/RAG工程
tags: [RAG, Chunking, BM25, RRF, Rerank, Query Routing, Evaluation, 引用, 拒答]
aliases: [RAG如何优化, RAG怎么配置, RAG检索调优, chunk如何设置, top_k怎么选]
status: verified
---

# RAG 工程调优实战指南

> 检索摘要：从解析、切块、索引、混合检索、重排、生成、拒答到评测，给出可复现调优流程。

## 本文索引

1. 快速执行清单
2. 文档解析与切块
3. 索引与增量更新
4. 查询路由与混合检索
5. 重排、上下文和生成
6. 评测实验
7. 性能优化
8. 故障排查与验收

## 快速执行清单

1. 固定一套不少于 100 题的分层测试集和当前基线，问题覆盖事实、概念、比较、多跳、OCR、拒答和误召回。
2. 文档先恢复标题、段落、列表、表格、页码和阅读顺序，再按语义章节切块；保存 `document_id/chunk_id/heading/page/version`。
3. 使用 Dense+BM25 分别召回，经 RRF 融合；操作、比较、多实体和总结问题采用不同 top_k 与查询策略。
4. 仅对有限候选重排，最终上下文去重并控制长度；回答只能引用实际传入模型的证据。
5. 用 Recall@K、Precision@K、MRR、引用准确率、完整性、拒答正确率和 P95 延迟做单变量实验。
6. 内容或模型变化采用 Profile 版本与后台增量索引；每次上线必须有结果报告、错误案例和可回滚配置。

## 2. 文档解析与切块

解析顺序：优先读取原生文本层；文本为空或质量低时才 OCR；复杂表格、双栏、公式和图表进入结构化解析。PDF 必须保留页码与块坐标，DOCX 保留标题层级，Markdown 保留 Heading。

切块不是固定字符截断。推荐先按标题/段落形成语义单元，再对超长单元递归切分。Overlap 只用于保留跨边界语义，过大会制造重复召回。实验记录：

```yaml
chunk_size: 800
chunk_overlap: 120
splitter: heading_then_recursive
min_chunk_chars: 80
max_table_rows_per_chunk: 20
```

数值只是起始配置。法规条款、代码、表格和对话记录应采用不同策略。

## 3. 索引与增量更新

为每个切块保存内容哈希和 Embedding Profile。上传时先去重；更新时只重算变化切块，成功后再切换文档版本。索引任务保存 queued/running/completed/failed、进度、错误、开始和结束时间。失败不能留下“数据库有记录但向量不存在”或反向不一致。

Profile 至少包含：模型 ID/revision、维度、归一化、向量模板、切块参数和代码版本。Profile 改变时新建索引，禁止新旧向量混查。

## 4. 查询路由与混合检索

```text
精确事实 → top_k 小、强调 BM25/标识符
比较问题 → 分对象查询、扩大候选、覆盖比较维度
多实体问题 → 每个实体拆分查询并检查证据齐全
操作问题 → 优先命中专项 Runbook 的快速执行清单
长文总结 → 限定文档，分层摘要，避免普通 top_k
闲聊 → 不检索或使用轻量回复
```

Dense 与 BM25 原始分数不可直接相加，RRF 使用排序名次融合更稳健。Query Rewrite 失败时必须回退原问题，不能阻断主链路。多查询会提高覆盖但也增加向量化、检索和去重成本。

## 5. 重排、上下文和生成

重排输入是 query-passage 对，只处理召回候选。最终上下文执行：去重、同文档配额、实体覆盖、相邻块合并、长度预算和来源编号。返回前验证引用编号存在、内容确实支持结论；低于阈值或缺少关键证据时明确拒答。

本地小模型生成慢时，先缩短证据和输出；对于稳定流程可直接返回经过审核的 Runbook 清单。不要用硬超时截断一个本可完成的长回答，应同时限制输出并支持流式/续写或结构化快速路径。

## 6. 评测实验

```yaml
experiments:
  baseline:
    chunk_size: 600
    chunk_overlap: 80
    top_k: 4
    reranker_enable: false
  optimized:
    chunk_size: 800
    chunk_overlap: 120
    top_k: 6
    reranker_enable: true
    reranker_top_n: 5
```

每次只改一个主要变量，否则无法归因。检索指标使用 expected document/chunk；生成指标包括关键词覆盖、事实完整性、引用支持度与人工/LLM Judge，但 Judge 需要抽样校准。拒答题单独统计 unsupported answer rate。

## 7. 性能优化

- 冷启动：模型缓存放数据盘，启动阶段报告真实模型加载进度并预热。
- 检索：缓存查询向量，限制候选数，Payload 字段建索引。
- 重排：只对 20–50 条短 passage 运行，必要时按问题类型关闭。
- 生成：去除重复历史、限制证据长度、按路由设置 max tokens。
- 并发：Embedding、Reranker、LLM 分别限流，后台索引不抢占在线问答全部资源。
- 观测：分别记录 parse/embed/search/rerank/generate 耗时，不能只记录总耗时。

## 8. 故障排查与验收

- 同义问题总返回相同内容：知识文档缺少具体章节、历史污染或路由没有识别任务类型。
- 检索正确但回答遗漏：上下文顺序、Prompt、模型能力或输出上限问题。
- 引用数量变化但内容无改善：候选重复或无关，先做文档/章节去重。
- 长问题中途停止：检查 max tokens、上下文窗口、客户端/服务端超时和续写逻辑。
- 评测成绩高但真实差：测试集泄漏、问题过于模板化或只评了关键词。

验收需要保存配置、代码版本、测试集版本、逐题结果、总体与分类指标、P95 延迟、错误案例和结论。没有这些证据不能声称“提升了多少百分点”。

