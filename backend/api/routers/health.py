import importlib.util
import os
import shutil

from fastapi import APIRouter

from backend.core.schemas import HealthResponse
from backend.api.dependencies import settings


router = APIRouter(tags=["Health"])


def _ocr_available() -> bool:
    rapidocr_ready = bool(importlib.util.find_spec("rapidocr") and importlib.util.find_spec("onnxruntime"))
    return bool(rapidocr_ready or shutil.which("tesseract") or os.getenv("TESSDATA_PREFIX"))


@router.get(
    "/api/health",
    response_model=HealthResponse,
    summary="服务健康检查",
    description="返回LLM、Embedding、Reranker、OCR、检索模式和鉴权配置状态。",
)
def health() -> HealthResponse:
    return HealthResponse(
        status="ok",
        llm_configured=bool(settings.api_key),
        llm_local=settings.api_base.startswith(("http://127.0.0.1", "http://localhost")),
        embedding_mode=settings.embedding_backend,
        llm_model=settings.llm_model,
        embedding_model=settings.embedding_model if settings.embedding_backend != "hash" else "local-hash-v1",
        embedding_profile=settings.embedding_profile,
        reranker_enabled=settings.reranker_enabled,
        reranker_model=settings.reranker_model if settings.reranker_enabled else None,
        query_rewrite_enabled=settings.query_rewrite_enabled and bool(settings.api_key),
        adaptive_top_k_enabled=settings.adaptive_top_k_enabled,
        retrieval_mode="Adaptive route + Dense + BM25 + RRF + Reranker"
        if settings.reranker_enabled
        else "Adaptive route + Dense + BM25 + RRF",
        ocr_enabled=settings.ocr_enabled,
        ocr_engine_available=_ocr_available(),
        table_extraction_enabled=settings.table_extraction_enabled,
        auth_enabled=settings.auth_enabled,
    )
