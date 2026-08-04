# 本机 Embedding 性能结论

检测时间：2026-08-03

## 当前运行环境

- Python 3.12
- PyTorch 2.13 CPU 版
- Embedding：BAAI/bge-m3，1024 维
- CPU：8 个逻辑处理器
- 当前批量大小：8
- 可见图形设备：Intel Iris Xe、NVIDIA GeForce MX450（约 2 GB 独立显存）

## 结论

当前 PyTorch 没有 CUDA，MX450 的显存不足以稳定容纳 BGE-M3、推理激活和运行时开销。
DirectML 也未安装，且在本机剩余内存较低时临时切换会增加崩溃和结果漂移风险。

因此保持 BGE-M3 CPU 推理和现有向量 profile，不更换模型、不重建已有向量。
批量扩库通过单工作线程后台索引、最多两个待处理文件和断点跳过来保证服务可用性。

## 实测样本

- NIST AI 600-1：238 个切块，约 19.2 分钟。
- OWASP LLM Top 10 2025：204 个切块，约 22.0 分钟。
- FastAPI 官方 README：45 个切块，约 4.9 分钟。
- Qdrant 官方 README：29 个切块，约 2.8 分钟。

下一次硬件升级时，优先使用支持 CUDA 且显存不少于 8 GB 的独立 GPU，或把 Embedding
拆分成独立推理服务，再通过相同评测集比较吞吐量和 Retrieval Recall，不能只比较速度。
