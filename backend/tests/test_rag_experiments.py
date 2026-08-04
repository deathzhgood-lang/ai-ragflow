from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from backend.evaluation.dataset import dataset_manifest, load_rag_dataset
from backend.evaluation.experiment_runner import ExperimentRunner
from backend.evaluation.metrics import percentile
from backend.evaluation.models import (
    ChunkExperimentConfig,
    RAGEvaluationCase,
    RAGExperimentRequest,
)


class DeterministicReranker:
    enabled = True

    def __init__(self, settings):
        self.settings = settings

    def score(self, query: str, passages: list[str]) -> list[float]:
        query_terms = set(query.lower().split())
        return [
            float(sum(term in passage.lower() for term in query_terms))
            for passage in passages
        ]


def test_dataset_format_and_experiment_request_validation():
    manifest = dataset_manifest("rag_evaluation_v1")
    cases = load_rag_dataset("rag_evaluation_v1")

    assert manifest["format"] == "rag-evaluation-jsonl-v1"
    assert manifest["count"] == len(cases) >= 10
    assert {"question", "ground_truth", "expected_keywords"}.issubset(
        manifest["fields"]
    )
    assert percentile([1, 2, 3, 4, 5], 80) == 4

    with pytest.raises(ValidationError):
        ChunkExperimentConfig(chunk_size=400, chunk_overlap=400)
    with pytest.raises(ValidationError):
        RAGExperimentRequest(
            chunk_configs=[
                ChunkExperimentConfig(chunk_size=300 + index, chunk_overlap=20)
                for index in range(9)
            ],
            top_ks=[1, 2],
            rerank_options=[False, True],
        )


def test_chunk_top_k_and_rerank_matrix_isolated_from_production(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setenv("RAG_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MODEL_CACHE_DIR", str(tmp_path / "models"))
    monkeypatch.setenv("EMBEDDING_BACKEND", "hash")
    monkeypatch.setenv("RERANKER_ENABLED", "false")
    monkeypatch.setenv("QUERY_REWRITE_ENABLED", "false")
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    from backend.core.config import get_settings
    from backend.rag.pipeline import RAGService

    service = RAGService(get_settings())
    try:
        content = (
            "# RAG 工作流\n"
            "RAG 包含文档索引、检索和答案生成三个阶段。"
            "混合检索结合向量语义检索与 BM25 关键词检索，RRF 用于融合排序。\n\n"
            "# 重排\n"
            "Reranker 对候选片段进行相关性重排，top-k 决定最终返回的证据数量。"
        )
        service.ingest("rag-evaluation.md", content.encode("utf-8"))
        production_chunk_ids = {
            row["id"]
            for row in service.db.chunks_for_profile(
                service.settings.embedding_profile
            )
        }
        service.reranker = DeterministicReranker(service.settings)

        cases = [
            RAGEvaluationCase(
                id="test-rag-001",
                category="RAG",
                question="RAG 有哪些阶段",
                ground_truth="索引、检索和生成。",
                expected_keywords=["索引", "检索", "生成"],
                evidence_keywords=["索引", "检索", "生成"],
                relevant_document_names=["rag-evaluation.md"],
            ),
            RAGEvaluationCase(
                id="test-rag-002",
                category="Retrieval",
                question="混合检索如何排序",
                ground_truth="向量检索和 BM25 经 RRF 融合，并可由 Reranker 重排。",
                expected_keywords=["向量", "BM25", "RRF", "Reranker"],
                evidence_keywords=["向量", "BM25", "RRF", "Reranker"],
                relevant_document_names=["rag-evaluation.md"],
            ),
        ]
        monkeypatch.setattr(
            "backend.evaluation.experiment_runner.load_rag_dataset",
            lambda _name: cases,
        )

        request = RAGExperimentRequest(
            dataset="test_dataset",
            chunk_configs=[
                ChunkExperimentConfig(chunk_size=300, chunk_overlap=30),
                ChunkExperimentConfig(chunk_size=600, chunk_overlap=60),
            ],
            top_ks=[1, 2],
            rerank_options=[False, True],
            generate_answers=False,
            persist=True,
        )
        result = ExperimentRunner(service).run(request)

        assert len(result["configurations"]) == 8
        assert {item["config"]["rerank"] for item in result["configurations"]} == {
            False,
            True,
        }
        assert {item["config"]["top_k"] for item in result["configurations"]} == {
            1,
            2,
        }
        assert all(item["cases"] for item in result["configurations"])
        assert all(
            "retrieved_documents" in case
            for item in result["configurations"]
            for case in item["cases"]
        )
        assert result["best_configuration"]["recommended"]

        json_path = result["artifacts"]["json"]
        markdown_path = result["artifacts"]["markdown"]
        with open(json_path, encoding="utf-8") as handle:
            persisted = json.load(handle)
        assert persisted["run_id"] == result["run_id"]
        assert "RAG 参数实验报告" in open(
            markdown_path,
            encoding="utf-8",
        ).read()

        current_chunk_ids = {
            row["id"]
            for row in service.db.chunks_for_profile(
                service.settings.embedding_profile
            )
        }
        assert current_chunk_ids == production_chunk_ids
    finally:
        service.close()
