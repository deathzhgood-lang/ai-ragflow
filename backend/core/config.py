from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / ".env")


def _default_data_dir() -> Path:
    drive_d = Path("D:/")
    if os.name == "nt" and drive_d.exists():
        return drive_d / "ragagent-runtime" / "data"
    return PROJECT_ROOT / ".data"


def _as_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    upload_dir: Path
    qdrant_dir: Path
    sqlite_path: Path
    api_base: str
    api_key: str
    llm_model: str
    llm_max_tokens: int
    llm_max_continuations: int
    embedding_api_base: str
    embedding_api_key: str
    embedding_model: str
    embedding_dimensions: int | None
    force_local_embeddings: bool
    embedding_backend: str
    embedding_cache_dir: Path
    embedding_device: str
    embedding_batch_size: int
    reranker_enabled: bool
    reranker_model: str
    reranker_device: str
    reranker_top_n: int
    reranker_max_length: int
    reranker_batch_size: int
    retrieval_candidate_limit: int
    query_rewrite_enabled: bool
    multi_query_count: int
    chunk_size: int
    chunk_overlap: int
    retrieval_top_k: int
    score_threshold: float
    ocr_enabled: bool
    ocr_language: str
    ocr_dpi: int
    table_extraction_enabled: bool
    adaptive_top_k_enabled: bool
    background_workers: int
    auth_enabled: bool
    api_keys_json: str
    auth_cookie_name: str
    auth_session_hours: int
    auth_invitation_hours: int
    knowledge_api_host: str
    knowledge_api_port: int
    knowledge_service_token: str
    knowledge_service_tenant_id: str
    knowledge_request_timeout_seconds: float
    knowledge_max_top_k: int
    knowledge_default_top_k: int
    knowledge_rate_limit_per_minute: int
    knowledge_retrieval_version: str
    knowledge_log_level: str
    log_level: str
    log_dir: Path
    metrics_enabled: bool

    @property
    def use_api_embeddings(self) -> bool:
        return self.embedding_backend == "api"

    @property
    def use_semantic_embeddings(self) -> bool:
        return self.embedding_backend == "bge-m3"

    @property
    def embedding_profile(self) -> str:
        if self.embedding_backend == "hash":
            return "local-hash-v1-1024"
        if self.embedding_backend == "bge-m3":
            safe_model = self.embedding_model.replace("/", "_").replace(":", "_")
            return f"local-{safe_model}-context-v2-{self.embedding_dimensions or 1024}"
        dimensions = self.embedding_dimensions or "native"
        safe_model = self.embedding_model.replace("/", "_").replace(":", "_")
        return f"api-{safe_model}-{dimensions}"


def get_settings() -> Settings:
    data_dir = Path(os.getenv("RAG_DATA_DIR", str(_default_data_dir()))).expanduser()
    api_key = os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY", "")
    api_base = (os.getenv("LLM_API_BASE") or os.getenv("OPENAI_BASE_URL") or "https://api.openai.com/v1").rstrip("/")
    embedding_key = os.getenv("EMBEDDING_API_KEY") or api_key
    embedding_base = (os.getenv("EMBEDDING_API_BASE") or api_base).rstrip("/")
    backend = os.getenv("EMBEDDING_BACKEND", "").strip().lower()
    if not backend:
        # 兼容旧配置：USE_LOCAL_EMBEDDINGS=true 继续使用轻量哈希向量。
        backend = "hash" if _as_bool(os.getenv("USE_LOCAL_EMBEDDINGS")) else "api"
    if backend not in {"api", "bge-m3", "hash"}:
        raise ValueError("EMBEDDING_BACKEND 必须是 api、bge-m3 或 hash。")

    default_model = "BAAI/bge-m3" if backend == "bge-m3" else "text-embedding-3-small"
    default_dimensions = "1024" if backend in {"bge-m3", "hash"} else "1536"
    dimensions_value = os.getenv("EMBEDDING_DIMENSIONS", default_dimensions).strip()
    dimensions = int(dimensions_value) if dimensions_value else None
    runtime_root = data_dir.parent

    settings = Settings(
        data_dir=data_dir,
        upload_dir=data_dir / "uploads",
        qdrant_dir=data_dir / "qdrant",
        sqlite_path=data_dir / "rag.sqlite3",
        api_base=api_base,
        api_key=api_key,
        llm_model=os.getenv("LLM_MODEL", "gpt-4.1-mini"),
        llm_max_tokens=max(800, int(os.getenv("LLM_MAX_TOKENS", "1800"))),
        llm_max_continuations=min(2, max(0, int(os.getenv("LLM_MAX_CONTINUATIONS", "1")))),
        embedding_api_base=embedding_base,
        embedding_api_key=embedding_key,
        embedding_model=os.getenv("EMBEDDING_MODEL", default_model),
        embedding_dimensions=dimensions,
        force_local_embeddings=_as_bool(os.getenv("USE_LOCAL_EMBEDDINGS")),
        embedding_backend=backend,
        embedding_cache_dir=Path(
            os.getenv("MODEL_CACHE_DIR", str(runtime_root / "models"))
        ).expanduser(),
        embedding_device=os.getenv("EMBEDDING_DEVICE", "cpu").strip() or "cpu",
        embedding_batch_size=max(1, int(os.getenv("EMBEDDING_BATCH_SIZE", "8"))),
        reranker_enabled=_as_bool(os.getenv("RERANKER_ENABLED"), True),
        reranker_model=os.getenv("RERANKER_MODEL", "BAAI/bge-reranker-v2-m3"),
        reranker_device=os.getenv("RERANKER_DEVICE", "cpu").strip() or "cpu",
        reranker_top_n=max(4, int(os.getenv("RERANKER_TOP_N", "6"))),
        reranker_max_length=max(256, int(os.getenv("RERANKER_MAX_LENGTH", "512"))),
        reranker_batch_size=max(1, int(os.getenv("RERANKER_BATCH_SIZE", "6"))),
        retrieval_candidate_limit=max(12, int(os.getenv("RETRIEVAL_CANDIDATE_LIMIT", "30"))),
        query_rewrite_enabled=_as_bool(os.getenv("QUERY_REWRITE_ENABLED"), True),
        multi_query_count=min(5, max(1, int(os.getenv("MULTI_QUERY_COUNT", "3")))),
        chunk_size=max(300, int(os.getenv("CHUNK_SIZE", "900"))),
        chunk_overlap=max(0, int(os.getenv("CHUNK_OVERLAP", "120"))),
        retrieval_top_k=max(2, int(os.getenv("RETRIEVAL_TOP_K", "6"))),
        score_threshold=float(os.getenv("SCORE_THRESHOLD", "0.24")),
        ocr_enabled=_as_bool(os.getenv("OCR_ENABLED"), True),
        ocr_language=os.getenv("OCR_LANGUAGE", "chi_sim+eng").strip() or "chi_sim+eng",
        ocr_dpi=max(120, min(400, int(os.getenv("OCR_DPI", "200")))),
        table_extraction_enabled=_as_bool(os.getenv("TABLE_EXTRACTION_ENABLED"), True),
        adaptive_top_k_enabled=_as_bool(os.getenv("ADAPTIVE_TOP_K_ENABLED"), True),
        background_workers=max(1, min(4, int(os.getenv("BACKGROUND_WORKERS", "1")))),
        auth_enabled=_as_bool(os.getenv("AUTH_ENABLED"), False),
        api_keys_json=os.getenv("RAG_API_KEYS", "{}").strip() or "{}",
        auth_cookie_name=os.getenv("AUTH_COOKIE_NAME", "rag_session").strip() or "rag_session",
        auth_session_hours=max(1, min(168, int(os.getenv("AUTH_SESSION_HOURS", "12")))),
        auth_invitation_hours=max(1, min(168, int(os.getenv("AUTH_INVITATION_HOURS", "72")))),
        knowledge_api_host=os.getenv("KNOWLEDGE_API_HOST", "0.0.0.0").strip() or "0.0.0.0",
        knowledge_api_port=max(1, min(65535, int(os.getenv("KNOWLEDGE_API_PORT", "8100")))),
        knowledge_service_token=os.getenv("KNOWLEDGE_SERVICE_TOKEN", "").strip(),
        knowledge_service_tenant_id=os.getenv("KNOWLEDGE_SERVICE_TENANT_ID", "").strip(),
        knowledge_request_timeout_seconds=max(
            0.1, min(120.0, float(os.getenv("KNOWLEDGE_REQUEST_TIMEOUT_SECONDS", "30")))
        ),
        knowledge_max_top_k=max(1, min(20, int(os.getenv("KNOWLEDGE_MAX_TOP_K", "20")))),
        knowledge_default_top_k=max(1, min(20, int(os.getenv("KNOWLEDGE_DEFAULT_TOP_K", "5")))),
        knowledge_rate_limit_per_minute=max(
            1, int(os.getenv("KNOWLEDGE_RATE_LIMIT_PER_MINUTE", "120"))
        ),
        knowledge_retrieval_version=os.getenv(
            "KNOWLEDGE_RETRIEVAL_VERSION", "2026-08-13"
        ).strip() or "2026-08-13",
        knowledge_log_level=os.getenv("KNOWLEDGE_LOG_LEVEL", os.getenv("LOG_LEVEL", "INFO")).upper(),
        log_level=os.getenv("LOG_LEVEL", "INFO").strip().upper() or "INFO",
        log_dir=Path(os.getenv("RAG_LOG_DIR", str(data_dir / "logs"))).expanduser(),
        metrics_enabled=_as_bool(os.getenv("METRICS_ENABLED"), True),
    )
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    settings.qdrant_dir.mkdir(parents=True, exist_ok=True)
    settings.embedding_cache_dir.mkdir(parents=True, exist_ok=True)
    settings.log_dir.mkdir(parents=True, exist_ok=True)
    return settings
