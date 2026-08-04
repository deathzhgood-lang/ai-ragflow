# Cloudflare 混合部署

该方案只把前端部署到 Cloudflare Workers。FastAPI、BGE-M3、Reranker、Qwen、Qdrant 和知识库继续保存在本机，Cloudflare Tunnel 仅暴露受保护的 API 入口。

## 运行结构

```text
GitHub -> Cloudflare Workers 前端 -> 同源 /api 代理
                                      |
                                      v
                            Cloudflare Tunnel 域名
                                      |
                                      v
                         127.0.0.1:8000 FastAPI
                                      |
                         本地模型、向量库和知识文件
```

浏览器只访问前端域名。Worker 会把 `/api/*` 转发到 `RAG_API_ORIGIN`，并在服务端注入 `RAG_API_KEY`，密钥不会发送给浏览器。

## 首次部署

1. 在 Cloudflare Zero Trust 中创建远程管理的 Tunnel。
2. 为 Tunnel 增加公开主机名，例如 `api-rag.example.com`，服务地址填写 `http://127.0.0.1:8000`。
3. 把 Tunnel token 单独保存到 `D:\ragagent-runtime\secrets\cloudflare-tunnel-token.txt`。该文件不得提交 GitHub。
4. 运行 `install-cloudflared.ps1`，程序会安装到 D 盘运行目录。
5. 先启动项目，再运行 `start-tunnel.ps1`。
6. 在 Cloudflare Worker 的运行时变量中配置：
   - `RAG_API_ORIGIN`：Tunnel 的 HTTPS API 地址，例如 `https://api-rag.example.com`。
   - `RAG_API_KEY`：与后端 `RAG_API_KEYS` 中某一项完全相同的长随机密钥。两项均应设置为加密变量。
7. 本机 `.env` 设置 `AUTH_ENABLED=true`，并在 `RAG_API_KEYS` 中为上述密钥分配用户和角色。
8. 将 GitHub 仓库连接到 Cloudflare Workers。构建命令使用 `npm run build`，部署命令使用 `npm run deploy -- --skip-build`。

## 日常更新

- 前端：推送 GitHub 后由 Cloudflare 自动生成预览并发布。
- 后端：运行项目根目录的 `update-from-github.ps1`。脚本只接受快进更新，先测试和构建，通过后才重启本地服务。
- 知识库：继续通过文档上传接口增量更新，不需要重新发布前端。
- 模型和运行数据：保存在 `D:\ragagent-runtime`，代码更新不会覆盖。

## 上线前安全要求

- GitHub 仓库建议先设为私有，确认无模型、上传文件、数据库、日志和 `.env` 后再决定是否公开。
- 不要把 Tunnel token、API key 或 Cloudflare API token写入仓库。
- 公网模式必须开启后端鉴权；不能只依赖一个难以猜测的 URL。
- 管理、日志、评测和文档上传接口应在 Cloudflare Access 中限制访问人员。
- 当前单机方案适合面试和演示；电脑关机、休眠或断网时服务会下线。

