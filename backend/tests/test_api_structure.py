def test_refactored_api_keeps_legacy_entrypoint_and_rag_routes(tmp_path, monkeypatch):
    monkeypatch.setenv("RAG_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MODEL_CACHE_DIR", str(tmp_path / "models"))
    monkeypatch.setenv("EMBEDDING_BACKEND", "hash")
    monkeypatch.setenv("RERANKER_ENABLED", "false")
    monkeypatch.setenv("QUERY_REWRITE_ENABLED", "false")
    monkeypatch.setenv("AUTH_ENABLED", "false")
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    from fastapi.testclient import TestClient

    from backend.api.app import app as refactored_app
    from backend.app.main import app as legacy_app

    assert refactored_app is legacy_app

    with TestClient(legacy_app) as client:
        health = client.get("/api/health")
        assert health.status_code == 200

        openapi = client.get("/openapi.json")
        assert openapi.status_code == 200
        paths = openapi.json()["paths"]
        assert "/api/health" in paths
        assert "/api/documents" in paths
        assert "/api/chat" in paths
        assert "/api/users/me" in paths
        assert "/api/conversations" in paths
        assert "/api/conversations/{conversation_id}" in paths

        current_user = client.get("/api/users/me")
        assert current_user.status_code == 200
        assert current_user.json()["id"] == "local-demo"

        upload = client.post(
            "/api/documents",
            files={
                "file": (
                    "rag.md",
                    "# RAG\n检索增强生成使用知识库证据回答问题。".encode("utf-8"),
                    "text/markdown",
                )
            },
        )
        assert upload.status_code == 201

        search = client.post("/api/search", json={"query": "RAG如何回答问题？"})
        assert search.status_code == 200
        assert search.json()["results"]

        chat = client.post(
            "/api/chat",
            json={"question": "RAG如何回答问题？", "history": []},
        )
        assert chat.status_code == 200
        assert chat.json()["grounded"]
        assert chat.json()["router"]["intent"] == "knowledge_query"
        conversation_id = chat.json()["conversation_id"]

        detail = client.get(f"/api/conversations/{conversation_id}")
        assert detail.status_code == 200
        assert [message["role"] for message in detail.json()["messages"]] == [
            "user",
            "assistant",
        ]

        casual = client.post(
            "/api/chat",
            json={"question": "你好", "history": []},
        )
        assert casual.status_code == 200
        assert casual.json()["router"]["intent"] == "casual_chat"
        assert casual.json()["sources"] == []
