# Docker Compose 单机部署

该目录提供本地单机容器化运行方式，不开放公网。服务由三个容器组成：

```text
浏览器 :3000
  └─ frontend（Vinext/React）
       └─ backend :8000（FastAPI + BGE-M3 + Reranker）
            └─ llm :8080（llama.cpp + Qwen3.5 GGUF）
```

模型和知识库不会复制进镜像：

- `${RAG_RUNTIME_ROOT}/models`：只读挂载给 llama.cpp，同时挂载给后端复用 BGE 缓存。
- `${RAG_RUNTIME_ROOT}/data`：保存上传文件、SQLite、Qdrant、日志和任务状态。
- 执行 `docker compose down` 不会删除这些目录。

## 前置条件

1. 安装并启动 Docker Desktop，推荐使用 WSL 2 后端。
2. 保证 Docker Desktop 可以访问 D 盘。
3. 确认本地模型存在：

```text
D:\ragagent-runtime\models\llm\Qwen_Qwen3.5-2B-Q4_K_M.gguf
```

Docker Desktop 官方 Windows 安装说明：
<https://docs.docker.com/desktop/setup/install/windows-install/>

## 启动

默认 CPU 模式兼容性最好：

```powershell
# 如果当前正在使用原生启动方式，先释放 3000、8000 和 8081 端口
powershell -ExecutionPolicy Bypass -File .\stop-demo.ps1

Copy-Item .\backend\deployment\compose.env.example `
  .\backend\deployment\compose.env

powershell -ExecutionPolicy Bypass `
  -File .\backend\deployment\docker-up.ps1
```

启动脚本会：

1. 检查 Docker 与模型文件；
2. 构建前端和后端镜像；
3. 启动 Qwen、FastAPI 和前端；
4. 等待健康检查；
5. 预热 BGE-M3 与 Reranker。

首次构建需要下载基础镜像和 Python 依赖，耗时取决于网络。后续启动会复用镜像缓存，
知识库、上传文件和模型始终保存在 `D:\ragagent-runtime`，不会写入容器临时层。

完成后访问：

- Web：<http://localhost:3000>
- API：<http://127.0.0.1:8000/docs>
- LLM：<http://127.0.0.1:8081/health>

## NVIDIA GPU 可选模式

Docker Desktop 已启用 NVIDIA GPU 支持后，可以执行：

```powershell
powershell -ExecutionPolicy Bypass `
  -File .\backend\deployment\docker-up.ps1 -Gpu
```

该模式使用官方 `server-cuda` 镜像。当前 `compose.env.example` 默认
`LLAMA_GPU_LAYERS=20`，是面向小显存设备的保守值。显存不足时降低该值；
显存充足时逐步提高。Compose GPU 预留要求见：
<https://docs.docker.com/compose/how-tos/gpu-support/>

## 停止

```powershell
powershell -ExecutionPolicy Bypass `
  -File .\backend\deployment\docker-down.ps1
```

停止不会删除 D 盘中的知识库和模型。需要查看状态或日志时：

```powershell
docker compose `
  --env-file .\backend\deployment\compose.env `
  -f .\backend\deployment\compose.yaml ps

docker compose `
  --env-file .\backend\deployment\compose.env `
  -f .\backend\deployment\compose.yaml logs -f
```

## 配置说明

- 修改 `PUBLIC_API_BASE` 后必须重新构建前端镜像。
- 单机本地模式默认 `AUTH_ENABLED=false`。
- 公网部署前必须开启鉴权、HTTPS、限流并替换 `LLM_API_KEY`。
- 默认只把后端与 LLM 端口绑定到 `127.0.0.1`，避免局域网直接访问内部接口。
- CPU 模式优先保证可运行；需要更高生成速度时再启用 GPU 覆盖配置。

llama.cpp 官方提供 `server`、`server-cuda`、`server-vulkan` 等镜像，
并支持通过 Docker 挂载本地 GGUF 模型：
<https://github.com/ggml-org/llama.cpp/blob/master/docs/docker.md>
