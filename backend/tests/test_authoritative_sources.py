import json

from backend.knowledge_sources import sync_authoritative_sources as sync


class FakeResponse:
    def __init__(self, payload, status_code=200):
        self.payload = payload
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)

    def json(self):
        return self.payload


def test_background_ingestion_skips_existing_and_checkpoints(tmp_path, monkeypatch):
    existing = tmp_path / "existing.md"
    queued = tmp_path / "queued.md"
    existing.write_text("existing", encoding="utf-8")
    queued.write_text("queued", encoding="utf-8")
    checkpoint = tmp_path / "checkpoint.json"
    polls = iter(
        [
            {"id": "job-1", "status": "running", "progress": 10},
            {
                "id": "job-1",
                "status": "completed",
                "progress": 100,
                "document_id": "doc-1",
                "result": {"id": "doc-1", "chunk_count": 3, "duplicate": False},
            },
        ]
    )

    def fake_get(url, **_kwargs):
        if url.endswith("/api/documents"):
            return FakeResponse([{"name": existing.name}])
        return FakeResponse(next(polls))

    def fake_post(url, **_kwargs):
        assert url.endswith("/api/documents/background")
        return FakeResponse({"id": "job-1", "status": "queued", "progress": 0}, 202)

    monkeypatch.setattr(sync.requests, "get", fake_get)
    monkeypatch.setattr(sync.requests, "post", fake_post)
    monkeypatch.setattr(sync.time, "sleep", lambda _seconds: None)

    result = sync.ingest_files_via_background_api(
        [existing, queued],
        "http://localhost:8000",
        None,
        max_pending=1,
        poll_interval=0.5,
        checkpoint=checkpoint,
    )

    assert result[0]["resume_skip"] is True
    assert result[1]["status"] == "completed"
    assert result[1]["document_id"] == "doc-1"
    assert result[1]["chunks"] == 3
    saved = json.loads(checkpoint.read_text(encoding="utf-8"))
    assert saved["pending"] == []
    assert len(saved["results"]) == 2


def test_background_refresh_uses_update_endpoint(tmp_path, monkeypatch):
    document = tmp_path / "refresh.md"
    document.write_text("new content", encoding="utf-8")
    polls = iter(
        [
            {
                "id": "job-update",
                "status": "completed",
                "progress": 100,
                "document_id": "doc-existing",
                "result": {"id": "doc-existing", "chunk_count": 2, "unchanged": False},
            }
        ]
    )
    called = []

    def fake_get(url, **_kwargs):
        if url.endswith("/api/documents"):
            return FakeResponse([{"id": "doc-existing", "name": document.name}])
        return FakeResponse(next(polls))

    def fake_put(url, **_kwargs):
        called.append(url)
        return FakeResponse({"id": "job-update", "status": "queued", "progress": 0}, 202)

    monkeypatch.setattr(sync.requests, "get", fake_get)
    monkeypatch.setattr(sync.requests, "put", fake_put)

    result = sync.ingest_files_via_background_api(
        [document],
        "http://localhost:8000",
        None,
        max_pending=1,
        poll_interval=0.5,
        refresh_existing=True,
    )

    assert called == ["http://localhost:8000/api/documents/doc-existing/background"]
    assert result[0]["document_id"] == "doc-existing"
    assert result[0]["chunks"] == 2
