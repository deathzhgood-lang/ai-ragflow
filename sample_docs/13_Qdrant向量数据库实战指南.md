---
title: Qdrant 向量数据库实战指南
kb_id: ai-runbook-qdrant
version: 2026.08
updated: 2026-08-04
domain: AI应用开发/向量数据库
tags: [Qdrant, Collection, Point, Payload, HNSW, Hybrid Search, RRF, 多租户, Snapshot]
aliases: [Qdrant如何配置, Qdrant怎么使用, Qdrant集合创建, Qdrant多租户, Qdrant混合检索]
status: verified
---

# Qdrant 向量数据库实战指南

> 检索摘要：覆盖集合设计、写入、过滤、多租户、混合检索、索引调优、备份恢复与验收。

## 本文索引

1. 快速执行清单
2. 集合设计
3. 创建集合与写入
4. 多租户和过滤
5. 混合检索与重排
6. 性能参数
7. 增量更新和备份
8. 故障排查与验收
9. 权威来源

## 快速执行清单

1. 固定 Embedding 模型、维度、归一化方式和距离度量，生成不可变的 `embedding_profile`；不同 Profile 不混写。
2. 创建集合并为 `tenant_id`、`document_id`、`source_type` 等过滤字段建立 Payload Index。
3. Point 使用稳定 ID，Payload 保存租户、文档、切块、页码、标题、内容哈希和版本；批量 upsert 后抽样查询。
4. 每次检索强制带租户过滤；多数场景采用“每个 Embedding Profile 一个集合 + Payload 分区”，不要为每个小用户建集合。
5. 先召回再调参：记录 Recall@K、MRR、P95 延迟；需要关键词能力时采用 dense+sparse 和 RRF，再对小候选集重排。
6. 定期创建快照并在独立环境演练恢复；模型或维度变化时新建 Profile/集合并双写或重建，不能原地混用。

## 2. 集合设计

Qdrant 的集合保存 Points；Point 包含一个或多个向量与 Payload。相同向量字段必须使用一致的维度和距离度量。余弦、点积、欧氏和曼哈顿距离的选择取决于编码器训练方式；对归一化语义向量常用 Cosine，但最终应遵循模型说明并通过评测确认。

推荐 Payload：

```json
{
  "tenant_id": "tenant-a",
  "document_id": "doc-123",
  "chunk_index": 7,
  "heading": "部署",
  "page_start": 12,
  "content_sha256": "...",
  "embedding_profile": "bge-m3-v1-1024"
}
```

不要只保存向量：没有文档与切块元数据就无法做权限过滤、引用、删除、增量更新和错误分析。

## 3. 创建集合与写入

```python
from qdrant_client import QdrantClient, models

client = QdrantClient(url="http://127.0.0.1:6333")
client.create_collection(
    collection_name="knowledge_bge_m3_v1",
    vectors_config=models.VectorParams(size=1024, distance=models.Distance.COSINE),
)

client.upsert(
    collection_name="knowledge_bge_m3_v1",
    points=[models.PointStruct(
        id="2d7d54d2-5a16-4c29-b5c9-1b7c9a6ed911",
        vector=[0.0] * 1024,
        payload={"tenant_id": "tenant-a", "document_id": "doc-123", "chunk_index": 0},
    )],
)
```

示例零向量只说明结构，真实写入必须使用模型生成的向量。批量写入要限制批大小并重试暂时性错误；Point ID 稳定可使 upsert 幂等。写数据库元数据与向量时设计补偿机制，避免只成功一边。

## 4. 多租户和过滤

官方建议多数多租户场景使用单集合加 Payload 分区。为高频过滤字段建立索引；租户字段可配置为 tenant 类型以改善共享分片中的局部性。只有租户数量有限且确实需要更强隔离时才考虑多集合或自定义分片。

```python
query_filter = models.Filter(
    must=[models.FieldCondition(
        key="tenant_id",
        match=models.MatchValue(value="tenant-a"),
    )]
)
result = client.query_points(
    collection_name="knowledge_bge_m3_v1",
    query=query_vector,
    query_filter=query_filter,
    limit=10,
)
```

隔离测试必须构造两个租户的相似文档，确认 A 的任何搜索、删除和更新都不能返回或修改 B 的 Point。

## 5. 混合检索与重排

Qdrant Query API 支持多阶段查询。Dense 处理语义相似，Sparse/关键词处理专有名词、编号和罕见词；RRF 根据多个排序中的名次融合，不要求原始分数处于同一尺度。使用命名向量时在集合 Schema 中分别声明 dense 与 sparse 表示。

推荐链路：

```text
query → dense top 40
      → sparse top 40
      → RRF top 20
      → cross-encoder rerank top 5
      → LLM
```

候选数不是越大越好：它同时影响召回、重排成本和最终上下文噪声。用固定评测集比较，而不是凭单个问题调参。

## 6. 性能参数

- HNSW 的 `m` 影响图连接度和内存/构建成本，`ef_construct` 影响建图质量与时间，查询 `hnsw_ef` 影响召回与延迟。
- Payload 过滤字段没有索引时，数据增大后延迟可能恶化；严格模式可阻止部分低效用法。
- 量化可降低内存，但可能损失召回；先建立未量化基线再做对比。
- 分片和副本用于容量、吞吐与高可用，不应代替租户权限校验。

## 7. 增量更新和备份

文档更新时先按 `document_id` 找到旧 Point，生成新切块和向量，成功后原子切换版本或删除旧版本。记录内容哈希，内容未变时跳过重复向量化。Embedding 模型、维度、归一化或切块策略变化时使用新 Profile，后台重建并在验收后切换读流量。

快照包含恢复集合所需的数据和索引信息，适合备份、迁移和跳过重新建索引。必须记录 Qdrant 版本、集合配置、快照校验和与恢复步骤，并定期做恢复演练。

## 8. 故障排查与验收

- 维度错误：检查模型真实输出维度与集合 Schema，不要截断或补零。
- 结果跨租户：过滤条件没有在数据库边界强制注入，属于安全缺陷。
- 关键词查不到：Dense 不是全文检索，增加 Sparse/BM25 或混合检索。
- top 20 随 limit 变化：HNSW 是近似搜索，扩大 limit 可能找到更优候选。
- 删除文档后仍返回：检查旧 Profile、缓存、重复 Point 与后台任务状态。

验收应包含：Recall@K、MRR、P50/P95 延迟、写入吞吐、过滤正确率、租户隔离、删除一致性、快照恢复和重建时间。

## 9. 权威来源

- Collections：https://qdrant.tech/documentation/manage-data/collections/
- Hybrid Queries：https://qdrant.tech/documentation/search/hybrid-queries/
- Multitenancy：https://qdrant.tech/documentation/tutorials/multiple-partitions/
- Snapshots：https://qdrant.tech/documentation/tutorials-operations/create-snapshot/

