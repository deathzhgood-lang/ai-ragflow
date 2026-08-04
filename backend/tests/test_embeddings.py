from dataclasses import replace

from backend.core.config import get_settings
from backend.rag.embedding import EmbeddingClient, lexical_tokens


def test_chinese_tokens_include_bigrams():
    tokens = lexical_tokens("员工请假流程")
    assert "请假" in tokens
    assert "流程" in tokens


def test_local_embedding_is_stable_and_normalized(tmp_path, monkeypatch):
    monkeypatch.setenv("RAG_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MODEL_CACHE_DIR", str(tmp_path / "models"))
    monkeypatch.setenv("EMBEDDING_BACKEND", "hash")
    monkeypatch.setenv("USE_LOCAL_EMBEDDINGS", "true")
    monkeypatch.delenv("EMBEDDING_API_KEY", raising=False)
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    settings = replace(
        get_settings(),
        data_dir=tmp_path,
        upload_dir=tmp_path / "uploads",
        qdrant_dir=tmp_path / "qdrant",
        sqlite_path=tmp_path / "db.sqlite3",
        embedding_api_key="",
        force_local_embeddings=True,
    )
    client = EmbeddingClient(settings)
    first = client.embed(["年假申请流程"])[0]
    second = client.embed(["年假申请流程"])[0]
    assert first == second
    assert abs(sum(value * value for value in first) - 1.0) < 1e-6
