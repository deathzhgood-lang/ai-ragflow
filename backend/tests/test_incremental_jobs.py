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
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    return RAGService(get_settings())


def test_incremental_update_preserves_document_id_and_replaces_chunks(tmp_path, monkeypatch):
    service = _service(tmp_path, monkeypatch)
    original, _ = service.ingest("ai.md", "# RAG\n旧内容：只使用向量检索。".encode())
    old_chunk_ids = {row["id"] for row in service.db.list_chunks(original["id"])}

    updated, unchanged = service.update(
        original["id"],
        "ai.md",
        "# RAG\n新内容：使用 Dense、BM25、RRF 和重排器进行混合检索。".encode(),
    )
    new_chunks = service.db.list_chunks(original["id"])
    assert not unchanged
    assert updated["id"] == original["id"]
    assert old_chunk_ids.isdisjoint({row["id"] for row in new_chunks})
    assert "BM25" in new_chunks[0]["content"]


def test_background_job_persists_completion(tmp_path, monkeypatch):
    service = _service(tmp_path, monkeypatch)
    manager = BackgroundIndexManager(service.db, workers=1)
    job = manager.submit("test", "demo.md", None, lambda: {"ok": True})
    deadline = time.time() + 3
    current = service.db.get_job(job["id"])
    while current and current["status"] not in {"completed", "failed"} and time.time() < deadline:
        time.sleep(0.02)
        current = service.db.get_job(job["id"])
    manager.shutdown()
    assert current is not None
    assert current["status"] == "completed"
    assert current["result"] == {"ok": True}
