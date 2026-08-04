# RAG Evaluation 模块

该模块用于比较 RAG 参数效果，而不是修改生产知识库。每组 chunk 参数都会建立独立的
内存向量索引，并复用项目现有的向量检索、BM25、RRF 和 Reranker。

## 测试数据格式

测试集位于 `test_dataset/*.jsonl`，每行是一道独立题目：

```json
{
  "id": "rag-001",
  "category": "RAG",
  "question": "RAG 的三个核心阶段是什么？",
  "ground_truth": "索引、检索和生成。",
  "expected_keywords": ["索引", "检索", "生成"],
  "evidence_keywords": ["索引", "检索", "生成"],
  "relevant_document_names": [],
  "answerable": true,
  "metadata": {"difficulty": "easy"}
}
```

- `expected_keywords`：生成答案准确率的可复现基础评分项。
- `evidence_keywords`：检索证据召回率的基础评分项。
- `relevant_document_names`：可选的相关文档标注；填写后优先按文档命中率计算 Retrieval Recall。
- `metadata`：难度、来源、版本等扩展信息。

内置数据集名称为 `rag_evaluation_v1`。

## 参数实验接口

```http
POST /api/evaluation/experiments
```

```json
{
  "dataset": "rag_evaluation_v1",
  "chunk_configs": [
    {"chunk_size": 600, "chunk_overlap": 80},
    {"chunk_size": 900, "chunk_overlap": 120}
  ],
  "top_ks": [3, 6],
  "rerank_options": [false, true],
  "document_ids": null,
  "case_ids": null,
  "limit": 12,
  "generate_answers": false,
  "persist": true
}
```

以上请求生成 `2 × 2 × 2 = 8` 组配置。单次请求最多允许 32 组，避免误操作导致
本地模型长时间占用资源。

首次演示可用 `document_ids` 限定专题文档，并用 `case_ids` 精确选择对应题目，
避免无关文档的重复向量化。

大知识库建议使用后台接口：

```http
POST /api/evaluation/experiments/background
```

任务状态通过 `GET /api/jobs/{job_id}` 查询。

其他接口：

- `GET /api/evaluation/datasets/{name}`：查看数据集清单。
- `GET /api/evaluation/experiments`：列出历史实验。
- `GET /api/evaluation/experiments/{run_id}`：读取完整实验明细。

## 输出

启用 `persist` 后会在运行数据目录的 `evaluation/results/` 生成：

- `{run_id}.json`：配置、逐题检索文档、答案、评分和耗时。
- `{run_id}.md`：便于阅读和面试展示的参数对比报告。

主要指标：

- Retrieval Recall：相关文档命中率，未提供文档标注时使用证据关键词召回率。
- Evidence Recall：检索片段对证据关键词的覆盖比例。
- Answer Accuracy：启用答案生成后，回答对标准关键词的覆盖比例。
- Response Time：平均响应时间和 P95 响应时间。

参数实验不启用查询重写和自适应 top-k，确保实验只改变声明的自变量。
为避免参数矩阵重复执行昂贵模型，实验会缓存相同模型输入的输出，同时把首次真实推理
耗时回填到缓存命中的配置，因此报告延迟代表一次未命中实验缓存的请求估算，而不是
后台批量任务的实际墙钟时间。

## AI Expert Evaluation v2

`datasets/ai_rag_eval_v2.json` 是面向当前人工智能专家知识库的独立黄金集，共
104 条问题，均衡覆盖基础事实、概念解释、多文档比较、多跳推理、长文档总结、
表格/OCR、无答案拒答和易误召回八类场景。

v2 使用稳定的文档名与章节/证据短语作为相关性标注，不依赖会随切块参数改变的
chunk ID。CLI 会为每组配置建立独立内存索引，复用现有文档解析、切块、BGE-M3、
BM25、RRF、BGE Reranker 和本地 Qwen 生成组件，不修改生产 Qdrant。

完整运行：

```powershell
D:\ragagent-runtime\.venv\Scripts\python.exe `
  -m backend.evaluation.run_eval `
  --config backend\evaluation\config.yaml
```

快速验证检索流程：

```powershell
D:\ragagent-runtime\.venv\Scripts\python.exe `
  -m backend.evaluation.run_eval `
  --config backend\evaluation\config.yaml `
  --limit 8 `
  --retrieval-only
```

JSON 明细保存到 `backend/evaluation/results/`，最新对比报告写入
`backend/evaluation/report.md`。JSON 对每道题保存检索切块、Dense/BM25/Reranker
分数、答案、引用、延迟与指标。Markdown 报告包含数据集规模、配置、聚合指标、
分类别指标、配置差异、错误案例和优化建议。每次运行还会在 `results/` 中保存与
JSON 同名的 Markdown 快照，避免后一次实验覆盖前一次报告。

若只调整了黄金集证据锚点，可以复用已保存结果重新计分，不需要再次执行模型：

```powershell
D:\ragagent-runtime\.venv\Scripts\python.exe `
  -m backend.evaluation.run_eval `
  --config backend\evaluation\config.yaml `
  --rescore backend\evaluation\results\<run_id>.json
```

若已完成耗时较长的全量检索，可以直接复用其中的切块和分数补跑生成评测：

```powershell
D:\ragagent-runtime\.venv\Scripts\python.exe `
  -m backend.evaluation.run_eval `
  --config backend\evaluation\config.yaml `
  --generate-from backend\evaluation\results\<run_id>.json
```

开发阶段可增加 `--sample-per-category 1`，从八个类别各取一道题，快速验证关键词
覆盖、引用准确率、答案完整度和 Unsupported Answer Rate。正式报告不要把该抽样
结果冒充为104题全量生成结果。

复用检索结果时，可以只重新生成指定实验，其他实验答案保持不变：

```powershell
D:\ragagent-runtime\.venv\Scripts\python.exe `
  -m backend.evaluation.run_eval `
  --config backend\evaluation\config.yaml `
  --generate-from backend\evaluation\results\<run_id>.json `
  --sample-per-category 1 `
  --experiment optimized
```

104 题本地生成耗时较长，正式运行应启用逐题检查点：

```powershell
D:\ragagent-runtime\.venv\Scripts\python.exe `
  -m backend.evaluation.run_eval `
  --config backend\evaluation\config.yaml `
  --generate-from backend\evaluation\results\<retrieval_run_id>.json `
  --experiment optimized `
  --checkpoint D:\ragagent-runtime\data\evaluation\optimized-v2.checkpoint.json `
  --checkpoint-every 1 `
  --max-retries 1
```

任务中断后使用完全相同的抽样和实验选项，并增加 `--resume`。已成功生成或正确拒答的题目会跳过，失败题会重新执行：

```powershell
D:\ragagent-runtime\.venv\Scripts\python.exe `
  -m backend.evaluation.run_eval `
  --config backend\evaluation\config.yaml `
  --generate-from backend\evaluation\results\<retrieval_run_id>.json `
  --experiment optimized `
  --checkpoint D:\ragagent-runtime\data\evaluation\optimized-v2.checkpoint.json `
  --resume
```

需要顺序完成 optimized 和 baseline 两组全量生成时，可在 optimized 进程运行期间启动接力脚本。它只会在 optimized 检查点完整后启动 baseline，并以 optimized 正式结果为输入，因此最终报告同时保留两组生成答案：

```powershell
powershell -ExecutionPolicy Bypass `
  -File backend\evaluation\continue-full-generation.ps1 `
  -OptimizedProcessId <optimized_pid>
```

评测还会记录长度合规率。该指标不会裁剪或改写模型答案，而是如实统计本地模型对不同问题类别答案长度要求的服从程度。

独立测试本地 BGE Reranker 在不同 passage 数量下的 CPU 耗时：

```powershell
D:\ragagent-runtime\.venv\Scripts\python.exe `
  -m backend.evaluation.benchmark_reranker `
  --result backend\evaluation\results\<full_run_id>.json `
  --sample-size 16 `
  --passage-counts 4 6
```

当前已完成的可复现实验：

- 104题全量检索报告：`results/0a40d8f1-f914-4a27-a5f1-017688cd99fb.md`
- Top-4 八类别生成抽样报告：`results/b6c35dec-4538-4720-8131-27e1d7a2803f.md`
- Reranker 独立性能基准：`results/reranker_benchmark_f4e62847-b0c3-4d7c-94b8-805389528059.json`
- 本轮参数选择与结论：`optimization_report.md`

## 权威资料在线专项评测

`datasets/ai_authority_eval_v1.json` 包含 24 道独立维护的问题，覆盖中国人工智能治理、
NIST AI 风险管理、OWASP AI 安全和官方工程技术栈。它用于补充 104 题黄金集，不替换或
静默修改原有基准。

直接评测当前已建立的在线索引：

```powershell
D:\ragagent-runtime\.venv\Scripts\python.exe `
  backend\evaluation\run_authority_eval.py `
  --top-k 5 `
  --profile-name current
```

回归指定案例时可重复传入 `--case-id authority-009`。评测会记录 Source Recall@K、
Source Precision@K、MRR、证据锚点召回率、平均延迟、P95 延迟、当前检索档位、完整召回
切块和缺失来源。每次运行均在 `results/` 保存 JSON 与 Markdown 快照，最新摘要同步写入
`authority_report.md`。
