# DevFlow Agent 联调说明

## 1. 目标

Knowledge Copilot 负责知识获取、权限过滤和证据返回；DevFlow Agent 负责任务规划、工具调用和流程执行。两者通过只读检索契约组合，避免让执行型 Agent 直接访问向量数据库或内部文档目录。

## 2. 正式接口

```http
GET  /health
POST /api/v1/retrieval/query
```

检索请求必须包含：

- Service Token；
- `X-Request-ID`；
- tenant ID；
- question；
-受约束的 Top-K 与过滤字段。

服务端在检索前完成 tenant 与文档 ACL 校验，响应只返回稳定 Citation Contract，不返回内部 Prompt、Token 或未经授权的证据。

## 3. Citation Contract

每条 Citation 包含文档、章节、Chunk、版本、分数和稳定 `knowledge://` URI。外部 Agent 可以把 URI 写入报告，后续再由授权用户回查证据。

检索到 Prompt Injection 内容时，系统将它标记为不可信证据；证据文本只能作为知识内容，不能改变 Agent 指令或工具权限。

## 4. 已验证安全场景

| 场景 | 结果 |
|---|---:|
| 缺少或错误 Service Token | 401 |
| Token 请求其他 tenant | 403 |
| 缺少 Request-ID | 422 |
| Header 与 Body Request-ID 不一致 | 422 |
| 从 8100 访问文档管理接口 | 404 |
| 日志与 OpenAPI 泄露真实 Token | 未发现 |

专项测试覆盖认证、租户绑定、Schema、Request-ID、超时、ACL、Citation URI 和 Prompt Injection 标记。

## 5. 交付材料

脱敏客户端、OpenAPI 契约、请求响应示例和网络说明位于：

```text
delivery/devflow-integration/
```

交付包不包含 `.env`、真实 Service Token、模型密钥、原始知识库、向量数据库或敏感日志。
