# 权威知识源同步

此目录只保存来源清单和同步程序，下载后的正文默认保存在
`D:\ragagent-runtime\authoritative_sources`，不会占用项目所在的 C 盘。

## 数据规则

- 只允许 `authority_sources.yaml` 中声明的官方来源。
- `full` 表示可下载并转换为带元数据的 Markdown。
- `metadata_only` 表示只保存标题、来源和版权说明，不抓取正文。
- 每份生成文件都包含来源 URL、发布者、版本、许可证、获取时间和 SHA-256。
- 同步清单 `manifest.json` 记录成功、跳过和失败状态，可重复执行。

## 执行

```powershell
D:\ragagent-runtime\.venv\Scripts\python.exe backend\knowledge_sources\sync_authoritative_sources.py
```

下载并直接录入当前本地知识库：

```powershell
D:\ragagent-runtime\.venv\Scripts\python.exe backend\knowledge_sources\sync_authoritative_sources.py --ingest
```

如果项目已经启动，使用现有 FastAPI 服务入库，避免直接打开正在使用的向量库：

```powershell
D:\ragagent-runtime\.venv\Scripts\python.exe backend\knowledge_sources\sync_authoritative_sources.py --ingest --api-base http://127.0.0.1:8000
```

批量资料应使用后台模式。默认最多保留两个未完成文件，防止长文档在内存中无限排队；
`ingestion_checkpoint.json` 会持续记录任务状态，重跑时自动跳过已经入库的文件：

```powershell
D:\ragagent-runtime\.venv\Scripts\python.exe backend\knowledge_sources\sync_authoritative_sources.py `
  --ingest --background --max-pending 2 --api-base http://127.0.0.1:8000
```

只刷新发生清洗规则或版本变化的指定来源，不重建其他文档：

```powershell
D:\ragagent-runtime\.venv\Scripts\python.exe backend\knowledge_sources\sync_authoritative_sources.py `
  --source-id owasp_ai_testing_guide_v1 --source-id owasp_aisvs_1_0 `
  --ingest --background --refresh-existing --api-base http://127.0.0.1:8000
```

首次建议先运行下载模式，检查 `manifest.json` 后再入库。重复执行时，RAG 服务会依据文件哈希跳过重复文档。
