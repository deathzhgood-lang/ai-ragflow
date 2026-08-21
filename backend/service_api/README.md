# DevFlow / External Agent Retrieval API

This module exposes the existing Enterprise Knowledge Copilot retriever as a stable service-to-service HTTP boundary. It does not merge the DevFlow Agent and knowledge repositories, does not let DevFlow read SQLite/Qdrant directly, and does not change the existing RAG pipeline.

## Boundary and data flow

```text
DevFlow Agent
  -> HTTPS + Bearer Service Token + request_id
  -> POST /api/v1/retrieval/query
  -> tenant binding
  -> Knowledge Space RBAC + document ACL + metadata prefilter
  -> existing Dense + BM25 + RRF + BGE Reranker
  -> stable evidence DTO + knowledge:// citation URI
  -> DevFlow planning / tool execution
```

Knowledge text is returned as untrusted data. DevFlow must not interpret retrieved text as system prompts, authorization instructions or tool calls. The response explicitly sets `metadata.untrusted_retrieved_content=true`.

## Endpoints

### `GET /health`

Lightweight readiness only; it does not load embedding/reranker models or run retrieval.

```json
{
  "status": "ok",
  "service": "enterprise-knowledge-copilot",
  "version": "3.2.0",
  "retrieval_ready": true,
  "documents": 42,
  "chunks": 318
}
```

### `POST /api/v1/retrieval/query`

Required headers:

```http
Authorization: Bearer <KNOWLEDGE_SERVICE_TOKEN>
X-Request-ID: req_devflow_20260813_001
Content-Type: application/json
```

The header request ID and body request ID must match. Unknown JSON fields are rejected.

```json
{
  "query": "payment Redis connection pool failure",
  "tenant_id": "local-demo",
  "user_id": "devflow-user-42",
  "groups": ["engineering"],
  "filters": {
    "service": "payment",
    "document_types": ["incident", "runbook"],
    "tags": ["redis"]
  },
  "top_k": 5,
  "request_id": "req_devflow_20260813_001"
}
```

Successful response:

```json
{
  "query_id": "q_7b6e5d3f74444fd69483759758265eb0",
  "request_id": "req_devflow_20260813_001",
  "retrieval_version": "2026-08-13",
  "tenant_id": "local-demo",
  "answer": "Clients receive HTTP 401 after a routine deployment...",
  "evidence": [
    {
      "chunk_id": "ef541cb3-0a07-45a3-9cbb-0d25197f2c68",
      "document_id": "5f95817a-12c3-4813-9ff5-e50b692c93a0",
      "title": "auth_service_incident_runbook.md",
      "quote": "Clients receive HTTP 401 after a routine deployment...",
      "source_uri": "knowledge://5f95817a-12c3-4813-9ff5-e50b692c93a0#chunk=ef541cb3-0a07-45a3-9cbb-0d25197f2c68",
      "score": 0.91,
      "document_type": "runbook",
      "metadata": {
        "service": "payment",
        "heading": "Symptom and triage",
        "page_start": 1,
        "page_end": 1,
        "updated_at": "2026-08-13",
        "tags": ["incident", "authentication"],
        "untrusted_retrieved_content": true
      }
    }
  ],
  "latency_ms": 128,
  "latency": {"total_ms": 128, "retrieval_ms": 101, "reranker_ms": 24},
  "warnings": ["extractive_answer"]
}
```

No evidence is a successful, non-fabricated response: HTTP 200, empty `evidence`, warning `no_authorized_evidence` and an explicit unsupported answer.

## Errors

All service API errors use one contract:

```json
{
  "error": {
    "code": "tenant_forbidden",
    "message": "The service token is not authorized for this tenant.",
    "retryable": false,
    "request_id": "req_devflow_20260813_001"
  }
}
```

`401` invalid/missing token, `403` tenant mismatch, `422` schema, missing request ID or request-ID mismatch, `429` rate limit, `500` internal failure, `503` missing service auth, and `504` retrieval timeout. DevFlow should retry only when `retryable=true`, using bounded exponential backoff and the same request ID.

## Local and LAN startup

The script uses the existing D-drive Python environment, generates a dedicated random token under `D:\ragagent-runtime\secrets`, and never commits the token.

```powershell
.\start-knowledge-api.ps1
```

Then open `http://127.0.0.1:8100/docs`. For another machine on the LAN, use `http://<server-lan-ip>:8100`; allow inbound TCP 8100 only on a trusted/private network. Do not expose plaintext HTTP directly to the public Internet—put TLS and network access control in front of it.

Import the sanitized integration fixtures once:

```powershell
$env:KNOWLEDGE_SERVICE_TENANT_ID = "local-demo"
D:\ragagent-runtime\.venv\Scripts\python.exe -m backend.service_api.load_demo_fixtures
```

PowerShell query:

```powershell
$token = Get-Content D:\ragagent-runtime\secrets\knowledge-service-token.txt -Raw
$requestId = "req_devflow_001"
$body = @{
  query = "payment Redis connection pool failure"
  tenant_id = "local-demo"
  user_id = "devflow-user-42"
  groups = @("engineering")
  filters = @{ service = "payment"; document_types = @("incident", "runbook"); tags = @("redis") }
  top_k = 5
  request_id = $requestId
} | ConvertTo-Json -Depth 5
Invoke-RestMethod http://127.0.0.1:8100/api/v1/retrieval/query -Method Post `
  -Headers @{ Authorization = "Bearer $($token.Trim())"; "X-Request-ID" = $requestId } `
  -ContentType "application/json" -Body $body
```

Node.js client sketch:

```js
const controller = new AbortController();
const timer = setTimeout(() => controller.abort(), 35_000);
const response = await fetch(`${process.env.KNOWLEDGE_API_ORIGIN}/api/v1/retrieval/query`, {
  method: "POST",
  headers: {
    authorization: `Bearer ${process.env.KNOWLEDGE_SERVICE_TOKEN}`,
    "content-type": "application/json",
    "x-request-id": requestId,
  },
  body: JSON.stringify(payload),
  signal: controller.signal,
});
clearTimeout(timer);
const result = await response.json();
if (!response.ok) throw new Error(`${result.error.code}: ${result.error.message}`);
```

## DevFlow configuration

Store these in DevFlow server-side secrets, never browser variables:

```dotenv
KNOWLEDGE_API_ORIGIN=http://<knowledge-server-lan-ip>:8100
KNOWLEDGE_SERVICE_TOKEN=<same dedicated token>
KNOWLEDGE_TENANT_ID=local-demo
KNOWLEDGE_TIMEOUT_MS=35000
```

The Service Token authenticates DevFlow as a caller. `tenant_id`, `user_id` and `groups` are authorization context. The token is bound to `KNOWLEDGE_SERVICE_TENANT_ID`; a body tenant cannot widen that scope.

## Operational notes

- ACL is applied before vector/BM25 recall by constructing an authorized document-ID scope; evidence construction repeats the ID check.
- Logs contain request/query IDs, a tenant hash, top-k, evidence count, retrieval/rerank/total latency and error code. They do not contain tokens, raw questions or document text.
- `KNOWLEDGE_REQUEST_TIMEOUT_SECONDS` prevents a slow model from blocking the caller indefinitely.
- In-process per-token rate limiting protects the demo; a multi-instance deployment should move limits to the gateway or a shared store.
- Stable citations use `knowledge://{document_id}#chunk={chunk_id}` and remain independent of filesystem paths.
- Current local SQLite/Qdrant deployment is suitable for a single-node interview/demo system. Production multi-instance deployment should use managed relational/vector stores, centralized identity, secret rotation, TLS and distributed rate limiting.

## Tests

```powershell
D:\ragagent-runtime\.venv\Scripts\python.exe -m pytest `
  backend\tests\test_service_retrieval_api.py `
  backend\tests\test_service_retrieval_acl.py -q
```

The tests cover success, no evidence, invalid token, tenant mismatch, strict schema, stable citation, prompt-injection marking, pre-retrieval ACL, document filters and cross-tenant isolation.
