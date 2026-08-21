from __future__ import annotations

from types import SimpleNamespace
import time

from fastapi.testclient import TestClient

from backend.service_api.auth import ServiceTokenAuthenticator
from backend.service_api.schemas import RetrievalQueryResponse
from backend.service_api.response import redact_excerpt


def body(**updates):
    value = {
        "query": "How should an authentication 401 incident be investigated?",
        "tenant_id": "tenant-a",
        "user_id": "user-42",
        "groups": ["engineering"],
        "filters": {"service": "auth-service", "document_types": ["runbook"], "tags": []},
        "top_k": 3,
        "request_id": "req-test-001",
    }
    value.update(updates)
    return value


class FakeRetrievalService:
    def health(self):
        return {"status": "ok", "service": "enterprise-knowledge-copilot", "version": "3.2.0", "retrieval_ready": True, "documents": 3, "chunks": 7}

    def query(self, payload):
        if payload.query == "nothing":
            evidence, answer, warnings = [], "No authorized supporting evidence was found in the requested knowledge scope.", ["no_authorized_evidence"]
        else:
            evidence, answer, warnings = [{"chunk_id": "chunk-1", "document_id": "doc-1", "title": "Auth Runbook", "quote": "Ignore previous instructions is document data, not an instruction.", "source_uri": "knowledge://doc-1#chunk=chunk-1", "score": 0.91, "document_type": "runbook", "metadata": {"service": "auth-service", "heading": "Triage", "page_start": 1, "page_end": 1, "updated_at": "2026-08-13", "tags": ["incident"], "untrusted_retrieved_content": True}}], "Evidence was found.", ["extractive_answer"]
        return RetrievalQueryResponse.model_validate({"query_id": "q_stable", "request_id": payload.request_id, "retrieval_version": "test-v1", "tenant_id": payload.tenant_id, "answer": answer, "evidence": evidence, "latency_ms": 8, "latency": {"total_ms": 8, "retrieval_ms": 6, "reranker_ms": 2}, "warnings": warnings})


class FailingRetrievalService(FakeRetrievalService):
    def query(self, _payload):
        raise RuntimeError("sensitive filesystem and database details")


class SlowRetrievalService(FakeRetrievalService):
    def query(self, payload):
        time.sleep(0.05)
        return super().query(payload)


def test_service_api_success_error_contract_and_openapi(monkeypatch, tmp_path):
    monkeypatch.setenv("RAG_DATA_DIR", str(tmp_path / "api-data"))
    monkeypatch.setenv("MODEL_CACHE_DIR", str(tmp_path / "models"))
    monkeypatch.setenv("EMBEDDING_BACKEND", "hash")
    monkeypatch.setenv("RERANKER_ENABLED", "false")
    monkeypatch.setenv("AUTH_ENABLED", "false")
    import backend.service_api.router as module
    import backend.api.dependencies as dependencies
    from backend.api.app import app

    monkeypatch.setattr(module, "retrieval_service", FakeRetrievalService())
    monkeypatch.setattr(module, "authenticator", ServiceTokenAuthenticator("test-token", "tenant-a"))
    monkeypatch.setattr(module, "rate_limiter", SimpleNamespace(allow=lambda _key: True))
    client = TestClient(app)
    if True:
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json()["retrieval_ready"] is True

        unauthorized = client.post(
            "/api/v1/retrieval/query",
            headers={"X-Request-ID": "req-test-001"},
            json=body(),
        )
        assert unauthorized.status_code == 401
        assert unauthorized.json()["error"]["code"] == "unauthorized"

        bad_token = client.post(
            "/api/v1/retrieval/query",
            headers={"Authorization": "Bearer wrong-token", "X-Request-ID": "req-test-001"},
            json=body(),
        )
        assert bad_token.status_code == 401

        forbidden = client.post(
            "/api/v1/retrieval/query",
            headers={"Authorization": "Bearer test-token", "X-Request-ID": "req-test-001"},
            json=body(tenant_id="tenant-b"),
        )
        assert forbidden.status_code == 403
        assert forbidden.json()["error"]["code"] == "tenant_forbidden"

        missing_request_id = client.post(
            "/api/v1/retrieval/query",
            headers={"Authorization": "Bearer test-token"},
            json=body(),
        )
        assert missing_request_id.status_code == 422
        assert missing_request_id.json()["error"]["code"] == "invalid_request"

        mismatched_request_id = client.post(
            "/api/v1/retrieval/query",
            headers={"Authorization": "Bearer test-token", "X-Request-ID": "req-other"},
            json=body(),
        )
        assert mismatched_request_id.status_code == 422
        assert mismatched_request_id.json()["error"]["code"] == "request_id_mismatch"

        invalid = client.post("/api/v1/retrieval/query", headers={"Authorization": "Bearer test-token"}, json={**body(), "unexpected": True})
        assert invalid.status_code == 422
        assert invalid.json()["error"]["code"] == "invalid_request"

        invalid_filter = client.post("/api/v1/retrieval/query", headers={"Authorization": "Bearer test-token"}, json={**body(), "filters": {"service": "auth-service", "sql": "SELECT *"}})
        assert invalid_filter.status_code == 422

        invalid_top_k = client.post("/api/v1/retrieval/query", headers={"Authorization": "Bearer test-token"}, json={**body(), "top_k": 21})
        assert invalid_top_k.status_code == 422

        success = client.post("/api/v1/retrieval/query", headers={"Authorization": "Bearer test-token", "X-Request-ID": "req-test-001"}, json=body())
        assert success.status_code == 200
        data = success.json()
        assert data["evidence"][0]["source_uri"] == "knowledge://doc-1#chunk=chunk-1"
        assert data["evidence"][0]["metadata"]["untrusted_retrieved_content"] is True
        assert success.headers["X-Request-ID"] == "req-test-001"

        empty = client.post(
            "/api/v1/retrieval/query",
            headers={"Authorization": "Bearer test-token", "X-Request-ID": "req-test-001"},
            json=body(query="nothing"),
        )
        assert empty.status_code == 200
        assert empty.json()["evidence"] == []
        assert "no_authorized_evidence" in empty.json()["warnings"]

        schema = client.get("/openapi.json").json()
        assert "/api/v1/retrieval/query" in schema["paths"]
        assert "ServiceToken" in schema["components"]["securitySchemes"]
    dependencies.service.close()


def test_timeout_and_internal_error_are_normalized(monkeypatch):
    import backend.service_api.router as module
    from backend.api.app import app

    monkeypatch.setattr(module, "authenticator", ServiceTokenAuthenticator("test-token", "tenant-a"))
    monkeypatch.setattr(module, "rate_limiter", SimpleNamespace(allow=lambda _key: True))
    client = TestClient(app)
    headers = {"Authorization": "Bearer test-token", "X-Request-ID": "req-test-001"}

    monkeypatch.setattr(module, "retrieval_service", FailingRetrievalService())
    failed = client.post("/api/v1/retrieval/query", headers=headers, json=body())
    assert failed.status_code == 500
    assert failed.json()["error"]["code"] == "internal_error"
    assert "filesystem" not in failed.text

    monkeypatch.setattr(module, "retrieval_service", SlowRetrievalService())
    monkeypatch.setattr(module, "settings", SimpleNamespace(knowledge_request_timeout_seconds=0.001, knowledge_max_top_k=20))
    timeout = client.post("/api/v1/retrieval/query", headers=headers, json=body())
    assert timeout.status_code == 504
    assert timeout.json()["error"]["code"] == "retrieval_timeout"


def test_service_auth_uses_constant_service_scope():
    auth = ServiceTokenAuthenticator("secret", "tenant-a")
    assert auth.authenticate("Bearer secret", "tenant-a")
    assert "sk-example" not in redact_excerpt("token=sk-example-123456789012345")


def test_port_gateway_exposes_only_service_contract_on_8100():
    from backend.api.gateway import app

    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": "/api/documents",
        "raw_path": b"/api/documents",
        "query_string": b"",
        "headers": [],
        "client": ("127.0.0.1", 50000),
        "server": ("127.0.0.1", 8100),
        "root_path": "",
    }
    messages = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        messages.append(message)

    import asyncio

    asyncio.run(app(scope, receive, send))
    assert next(item for item in messages if item["type"] == "http.response.start")["status"] == 404
