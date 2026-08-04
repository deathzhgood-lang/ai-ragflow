import time

from backend.core.config import get_settings
from backend.rag.pipeline import RAGService
from backend.workers.index_manager import BackgroundIndexManager


def _service(tmp_path, monkeypatch):
    monkeypatch.setenv("RAG_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MODEL_CACHE_DIR", str(tmp_path / "models"))
    monkeypatch.setenv("EMBEDDING_BACKEND", "hash")
    monkeypatch.setenv("RERANKER_ENABLED", "false")
    monkeypatch.setenv("QUERY_REWRITE_ENABLED", "false")
    monkeypatch.setenv("AUTH_ENABLED", "false")
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    return RAGService(get_settings())


def test_conversations_and_messages_are_isolated_by_user(tmp_path, monkeypatch):
    service = _service(tmp_path, monkeypatch)
    service.db.ensure_user("user-a", "用户 A", "viewer")
    service.db.ensure_user("user-b", "用户 B", "viewer")

    conversation = service.db.create_conversation("user-a", "A 的私有会话")
    service.db.add_message(conversation["id"], "user-a", "user", "A 的问题")
    service.db.add_message(
        conversation["id"],
        "user-a",
        "assistant",
        "A 的答案",
    )

    try:
        service.db.add_message(
            conversation["id"],
            "user-b",
            "user",
            "越权写入",
        )
    except KeyError:
        pass
    else:
        raise AssertionError("其他用户不应能向私有会话写入消息")

    assert service.db.get_conversation(conversation["id"], "user-a") is not None
    assert len(service.db.list_messages(conversation["id"], "user-a")) == 2
    assert service.db.get_conversation(conversation["id"], "user-b") is None
    assert service.db.list_messages(conversation["id"], "user-b") == []
    assert service.db.delete_conversation(conversation["id"], "user-b") is False
    assert service.db.get_conversation(conversation["id"], "user-a") is not None


def test_documents_and_retrieval_are_isolated_by_owner(tmp_path, monkeypatch):
    service = _service(tmp_path, monkeypatch)
    document_a, _ = service.ingest(
        "alpha.md",
        "# 私有代号\n用户 A 的项目代号是 ALPHA-731。".encode("utf-8"),
        owner_id="user-a",
    )
    document_b, _ = service.ingest(
        "beta.md",
        "# 私有代号\n用户 B 的项目代号是 BETA-904。".encode("utf-8"),
        owner_id="user-b",
    )

    assert {item["id"] for item in service.list_documents("user-a")} == {
        document_a["id"]
    }
    assert {item["id"] for item in service.list_documents("user-b")} == {
        document_b["id"]
    }

    hits_a = service.search("ALPHA-731", top_k=3, owner_id="user-a")
    hits_b = service.search("BETA-904", top_k=3, owner_id="user-b")
    assert hits_a and all(hit.document_id == document_a["id"] for hit in hits_a)
    assert hits_b and all(hit.document_id == document_b["id"] for hit in hits_b)

    unauthorized = service.search(
        "BETA-904",
        top_k=3,
        document_ids=[document_b["id"]],
        owner_id="user-a",
    )
    assert unauthorized == []


def test_background_jobs_are_isolated_by_owner(tmp_path, monkeypatch):
    service = _service(tmp_path, monkeypatch)
    manager = BackgroundIndexManager(service.db, workers=1)
    job = manager.submit(
        "test",
        "private.md",
        None,
        lambda: {"ok": True},
        owner_id="user-a",
    )
    deadline = time.time() + 3
    current = service.db.get_job(job["id"], "user-a")
    while current and current["status"] not in {"completed", "failed"} and time.time() < deadline:
        time.sleep(0.02)
        current = service.db.get_job(job["id"], "user-a")
    manager.shutdown()

    assert current is not None
    assert current["status"] == "completed"
    assert service.db.get_job(job["id"], "user-b") is None
    assert service.db.list_jobs(owner_id="user-b") == []
