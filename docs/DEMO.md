# 项目演示指南

## 1. 推荐演示顺序

完整演示控制在 5–8 分钟：

1. **企业知识中心**：展示知识域、文档数量、Chunk 数量和模型状态；
2. **知识域与文档**：展示版本、作者、标签、生命周期以及结构化 Chunk；
3. **检索实验**：运行一个问题，解释 Dense、BM25、RRF 和 Reranker；
4. **智能问答**：限定知识域提问，查看 Router 决策、结构化答案和 Citation；
5. **成员与权限**：说明 tenant、角色和 Knowledge Space ACL；
6. **评测结果**：展示 104 题数据集以及 Recall、Precision、MRR 对照结果。

## 2. 推荐问题

- `RAG 和模型微调应该如何选择？`
- `登录接口返回 401 应该如何排查？`
- `Redis 连接超时有哪些排查步骤？`
- `P1 生产事故由谁负责，升级流程是什么？`
- `知识库没有证据时系统应该如何处理？`

前两类展示技术知识，后三类展示企业知识域路由、跨文档检索和拒答边界。

## 3. 启动前检查

```powershell
powershell -ExecutionPolicy Bypass -File .\start-demo.ps1
```

确认以下地址：

- <http://localhost:3000>
- <http://127.0.0.1:8000/api/health>
- <http://127.0.0.1:8100/health>
- <http://127.0.0.1:8081/health>

启动脚本会预热 Qwen、BGE-M3 和 Reranker。演示前至少运行一次检索问题，避免把冷启动时间误认为接口性能。

## 4. 账号说明

仓库不保存默认密码。演示账号通过本地脚本创建，密码必须作为命令参数传入：

```powershell
D:\ragagent-runtime\.venv\Scripts\python.exe scripts\seed_demo_users.py `
  --admin-password "your-strong-admin-password" `
  --editor-password "your-strong-editor-password" `
  --viewer-password "your-strong-viewer-password"
```

## 5. 面试讲解重点

- 先讲业务问题：知识分散、Bug 经验难复用、权限与可信度；
- 再讲链路设计：文档结构、混合检索、重排与引用；
- 用评测数据解释为什么采用当前参数；
- 主动说明 SQLite、本地 Qdrant 和单机推理的生产边界；
- 强调 Agent 是受控 Router，不是无边界自主 Agent。
