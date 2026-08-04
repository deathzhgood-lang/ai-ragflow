from __future__ import annotations

import hashlib
import json
import time
import uuid
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np

from backend.rag.chunking import chunk_sections
from backend.rag.document_loader import parse_document
from backend.rag.generation import answer_question
from backend.rag.rerank import Reranker
from backend.rag.retrieval import Retriever

from .dataset import load_rag_dataset
from .metrics import document_recall, keyword_coverage, percentile
from .models import ChunkExperimentConfig, RAGEvaluationCase, RAGExperimentRequest
from .report_generator import write_experiment_artifacts


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class InMemoryEvaluationDatabase:
    """Retriever-compatible, read-only chunk metadata store."""

    def __init__(self, rows: list[dict[str, Any]], profile: str) -> None:
        self.rows = rows
        self.profile = profile
        self._by_id = {row["id"]: row for row in rows}

    def chunks_for_profile(
        self,
        profile: str,
        document_ids: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        if profile != self.profile:
            return []
        allowed = set(document_ids or [])
        return [
            dict(row)
            for row in self.rows
            if not allowed or row["document_id"] in allowed
        ]

    def get_chunks_by_ids(self, chunk_ids: list[str]) -> dict[str, dict[str, Any]]:
        return {
            chunk_id: dict(self._by_id[chunk_id])
            for chunk_id in chunk_ids
            if chunk_id in self._by_id
        }


class InMemoryEvaluationVectorStore:
    """Retriever-compatible cosine vector index used only inside an experiment."""

    def __init__(self, rows: list[dict[str, Any]], vectors: list[list[float]]) -> None:
        self.rows = rows
        self.ids = [row["id"] for row in rows]
        matrix = np.asarray(vectors, dtype=np.float32)
        if matrix.ndim != 2 or matrix.shape[0] != len(rows):
            raise ValueError("评测向量数量与切片数量不一致")
        norms = np.linalg.norm(matrix, axis=1, keepdims=True)
        self.matrix = matrix / np.maximum(norms, 1e-12)

    def search(
        self,
        vector: list[float],
        limit: int,
        document_ids: list[str] | None = None,
    ) -> list[tuple[str, float]]:
        query = np.asarray(vector, dtype=np.float32)
        query = query / max(float(np.linalg.norm(query)), 1e-12)
        scores = self.matrix @ query
        allowed = set(document_ids or [])
        ranked = sorted(
            (
                (self.ids[index], float(score))
                for index, score in enumerate(scores)
                if not allowed or self.rows[index]["document_id"] in allowed
            ),
            key=lambda item: item[1],
            reverse=True,
        )
        return ranked[:limit]


class CachedEvaluationEmbeddings:
    """Reuse query vectors across all configurations in a single experiment."""

    def __init__(self, base: Any) -> None:
        self.base = base
        self.cache: dict[tuple[str, ...], tuple[list[list[float]], float]] = {}
        self.reused_compute_ms = 0.0

    def embed(self, texts: list[str]) -> list[list[float]]:
        key = tuple(texts)
        cached = self.cache.get(key)
        if cached:
            vectors, compute_ms = cached
            self.reused_compute_ms = compute_ms
            return vectors
        before = time.perf_counter()
        vectors = self.base.embed(texts)
        compute_ms = (time.perf_counter() - before) * 1000
        self.cache[key] = (vectors, compute_ms)
        self.reused_compute_ms = 0.0
        return vectors


class CachedEvaluationReranker:
    """Avoid repeating Cross-Encoder work for the same query/passage pair."""

    def __init__(
        self,
        base: Any,
        cache: dict[tuple[str, tuple[str, ...]], tuple[list[float], float]],
    ) -> None:
        self.base = base
        self.cache = cache
        self.settings = base.settings
        self.reused_compute_ms = 0.0

    @property
    def enabled(self) -> bool:
        return self.base.enabled

    def score(self, query: str, passages: list[str]) -> list[float]:
        key = (query, tuple(passages))
        cached = self.cache.get(key)
        if cached:
            scores, compute_ms = cached
            self.reused_compute_ms = compute_ms
            return scores
        before = time.perf_counter()
        scores = self.base.score(query, passages)
        compute_ms = (time.perf_counter() - before) * 1000
        self.cache[key] = (scores, compute_ms)
        self.reused_compute_ms = 0.0
        return scores


class ExperimentRunner:
    def __init__(
        self,
        rag_service: Any,
        owner_id: str = "local-demo",
    ) -> None:
        self.service = rag_service
        self.owner_id = owner_id
        self.result_dir = Path(rag_service.settings.data_dir) / "evaluation" / "results"

    def run(self, request: RAGExperimentRequest) -> dict[str, Any]:
        started_at = _utc_now()
        cases = load_rag_dataset(request.dataset)
        if request.case_ids:
            requested_case_ids = set(request.case_ids)
            cases = [case for case in cases if case.id in requested_case_ids]
            missing_case_ids = requested_case_ids - {case.id for case in cases}
            if missing_case_ids:
                raise ValueError(
                    f"评测集中找不到题目：{', '.join(sorted(missing_case_ids))}"
                )
        if request.limit:
            cases = cases[: request.limit]
        if not cases:
            raise ValueError("没有符合条件的评测题目")
        evaluation_embeddings = CachedEvaluationEmbeddings(self.service.embeddings)
        rerank_cache: dict[
            tuple[str, tuple[str, ...]],
            tuple[list[float], float],
        ] = {}
        documents, parsed_documents, warnings = self._load_documents(request.document_ids)

        configurations: list[dict[str, Any]] = []
        for chunk_config in request.chunk_configs:
            database, vector_store, chunk_count = self._build_corpus(
                parsed_documents,
                chunk_config,
            )
            for top_k in request.top_ks:
                for rerank_enabled in request.rerank_options:
                    configurations.append(
                        self._run_configuration(
                            cases=cases,
                            database=database,
                            vector_store=vector_store,
                            evaluation_embeddings=evaluation_embeddings,
                            rerank_cache=rerank_cache,
                            chunk_config=chunk_config,
                            chunk_count=chunk_count,
                            top_k=top_k,
                            rerank_enabled=rerank_enabled,
                            generate_answers=request.generate_answers,
                        )
                    )

        result: dict[str, Any] = {
            "run_id": str(uuid.uuid4()),
            "owner_id": self.owner_id,
            "dataset": request.dataset,
            "dataset_format": "rag-evaluation-jsonl-v1",
            "started_at": started_at,
            "finished_at": _utc_now(),
            "document_count": len(documents),
            "question_count": len(cases),
            "generate_answers": request.generate_answers,
            "timing_mode": "cold_request_estimate_with_reused_model_outputs",
            "parse_warnings": warnings,
            "configurations": configurations,
            "best_configuration": self._choose_best(configurations),
        }
        if request.persist:
            json_path = self.result_dir / f"{result['run_id']}.json"
            markdown_path = self.result_dir / f"{result['run_id']}.md"
            result["artifacts"] = {
                "json": str(json_path),
                "markdown": str(markdown_path),
            }
            json_path, markdown_path = write_experiment_artifacts(result, self.result_dir)
        return result

    def list_results(self) -> list[dict[str, Any]]:
        if not self.result_dir.exists():
            return []
        items: list[dict[str, Any]] = []
        for path in sorted(
            self.result_dir.glob("*.json"),
            key=lambda item: item.stat().st_mtime,
            reverse=True,
        ):
            try:
                result = json.loads(path.read_text(encoding="utf-8"))
                if result.get("owner_id", "local-demo") != self.owner_id:
                    continue
                items.append(
                    {
                        "run_id": result["run_id"],
                        "dataset": result["dataset"],
                        "started_at": result["started_at"],
                        "finished_at": result["finished_at"],
                        "document_count": result["document_count"],
                        "question_count": result["question_count"],
                        "configuration_count": len(result["configurations"]),
                        "best_configuration": result.get("best_configuration"),
                    }
                )
            except (KeyError, json.JSONDecodeError, OSError):
                continue
        return items

    def get_result(self, run_id: str) -> dict[str, Any] | None:
        try:
            safe_id = str(uuid.UUID(run_id))
        except ValueError:
            return None
        path = self.result_dir / f"{safe_id}.json"
        if not path.exists():
            return None
        result = json.loads(path.read_text(encoding="utf-8"))
        if result.get("owner_id", "local-demo") != self.owner_id:
            return None
        return result

    def _load_documents(
        self,
        document_ids: list[str] | None,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
        documents = self.service.db.list_documents(owner_id=self.owner_id)
        if document_ids:
            requested = set(document_ids)
            documents = [doc for doc in documents if doc["id"] in requested]
            missing = requested - {doc["id"] for doc in documents}
            if missing:
                raise ValueError(f"找不到文档：{', '.join(sorted(missing))}")
        if not documents:
            raise ValueError("知识库中没有可用于评测的文档")

        parsed_documents: list[dict[str, Any]] = []
        warnings: list[str] = []
        for document in documents:
            try:
                file_path = Path(document["file_path"])
                if not file_path.exists():
                    raise FileNotFoundError(str(file_path))
                parsed = parse_document(
                    document["name"],
                    file_path.read_bytes(),
                    self.service.parser_options,
                )
                parsed_documents.append(
                    {
                        "id": document["id"],
                        "name": document["name"],
                        "sections": parsed.sections,
                    }
                )
                warnings.extend(
                    f"{document['name']}：{warning}" for warning in parsed.warnings
                )
            except Exception as exc:
                warnings.append(f"{document['name']}：解析失败（{exc}）")
        if not parsed_documents:
            raise ValueError("所选文档均无法解析，不能执行实验")
        return documents, parsed_documents, warnings

    def _build_corpus(
        self,
        parsed_documents: list[dict[str, Any]],
        chunk_config: ChunkExperimentConfig,
    ) -> tuple[InMemoryEvaluationDatabase, InMemoryEvaluationVectorStore, int]:
        profile = (
            f"evaluation:{chunk_config.chunk_size}:{chunk_config.chunk_overlap}"
        )
        rows: list[dict[str, Any]] = []
        for document in parsed_documents:
            chunks = chunk_sections(
                document["sections"],
                target_size=chunk_config.chunk_size,
                overlap=chunk_config.chunk_overlap,
            )
            for chunk in chunks:
                identity = (
                    f"{document['id']}:{chunk_config.chunk_size}:"
                    f"{chunk_config.chunk_overlap}:{chunk.index}:{chunk.content}"
                )
                chunk_id = hashlib.sha1(identity.encode("utf-8")).hexdigest()
                rows.append(
                    {
                        "id": chunk_id,
                        "document_id": document["id"],
                        "document_name": document["name"],
                        "profile": profile,
                        "chunk_index": chunk.index,
                        "heading": chunk.heading,
                        "content": chunk.content,
                        "page_start": chunk.page_start,
                        "page_end": chunk.page_end,
                    }
                )
        if not rows:
            raise ValueError("当前切块参数没有产生任何文本切片")

        embedding_texts = [
            self.service._embedding_text(row["document_name"], row) for row in rows
        ]
        vectors = self.service.embeddings.embed(embedding_texts)
        database = InMemoryEvaluationDatabase(rows, profile)
        vector_store = InMemoryEvaluationVectorStore(rows, vectors)
        return database, vector_store, len(rows)

    def _run_configuration(
        self,
        *,
        cases: list[RAGEvaluationCase],
        database: InMemoryEvaluationDatabase,
        vector_store: InMemoryEvaluationVectorStore,
        evaluation_embeddings: CachedEvaluationEmbeddings,
        rerank_cache: dict[
            tuple[str, tuple[str, ...]],
            tuple[list[float], float],
        ],
        chunk_config: ChunkExperimentConfig,
        chunk_count: int,
        top_k: int,
        rerank_enabled: bool,
        generate_answers: bool,
    ) -> dict[str, Any]:
        reranker = self._reranker(rerank_enabled, rerank_cache)
        retriever = Retriever(
            db=database,
            embeddings=evaluation_embeddings,
            vectors=vector_store,
            reranker=reranker,
            profile=database.profile,
        )
        case_results: list[dict[str, Any]] = []
        for case in cases:
            before = time.perf_counter()
            candidate_limit = max(
                self.service.settings.retrieval_candidate_limit,
                top_k * 5,
            )
            hits = retriever.search(
                case.question,
                top_k=top_k,
                candidate_limit=candidate_limit,
            )
            evidence = "\n".join(hit.content for hit in hits)
            evidence_keywords = case.evidence_keywords or case.expected_keywords
            evidence_score = keyword_coverage(evidence, evidence_keywords)
            doc_score = document_recall(
                [hit.document_name for hit in hits],
                case.relevant_document_names,
            )
            retrieval_score = doc_score if doc_score is not None else evidence_score

            answer: str | None = None
            answer_mode = "retrieval_only"
            answer_score: float | None = None
            if generate_answers:
                answer, answer_mode = answer_question(
                    self.service.settings,
                    case.question,
                    [],
                    hits,
                )
                answer_score = keyword_coverage(answer, case.expected_keywords)
            elapsed_ms = (time.perf_counter() - before) * 1000
            elapsed_ms += evaluation_embeddings.reused_compute_ms
            elapsed_ms += getattr(reranker, "reused_compute_ms", 0.0)

            case_results.append(
                {
                    "case_id": case.id,
                    "category": case.category,
                    "question": case.question,
                    "ground_truth": case.ground_truth,
                    "retrieved_documents": [
                        {
                            "chunk_id": hit.chunk_id,
                            "document_id": hit.document_id,
                            "document_name": hit.document_name,
                            "heading": hit.heading,
                            "page_start": hit.page_start,
                            "page_end": hit.page_end,
                            "score": hit.score,
                            "semantic_score": hit.semantic_score,
                            "keyword_score": hit.keyword_score,
                            "rerank_score": hit.rerank_score,
                            "content": hit.content,
                        }
                        for hit in hits
                    ],
                    "answer": answer,
                    "answer_mode": answer_mode,
                    "metrics": {
                        "retrieval_recall": retrieval_score,
                        "evidence_recall": evidence_score,
                        "document_recall": doc_score,
                        "answer_accuracy": answer_score,
                        "response_time_ms": elapsed_ms,
                    },
                }
            )

        retrieval_values = [
            item["metrics"]["retrieval_recall"] for item in case_results
        ]
        evidence_values = [item["metrics"]["evidence_recall"] for item in case_results]
        document_values = [
            item["metrics"]["document_recall"]
            for item in case_results
            if item["metrics"]["document_recall"] is not None
        ]
        answer_values = [
            item["metrics"]["answer_accuracy"]
            for item in case_results
            if item["metrics"]["answer_accuracy"] is not None
        ]
        response_values = [
            item["metrics"]["response_time_ms"] for item in case_results
        ]
        config = {
            "chunk_size": chunk_config.chunk_size,
            "chunk_overlap": chunk_config.chunk_overlap,
            "top_k": top_k,
            "rerank": rerank_enabled,
        }
        config_id = hashlib.sha1(
            json.dumps(config, sort_keys=True).encode("utf-8")
        ).hexdigest()[:10]
        return {
            "config_id": config_id,
            "config": config,
            "chunk_count": chunk_count,
            "rerank_applied": reranker.enabled,
            "metrics": {
                "retrieval_recall": self._average(retrieval_values),
                "evidence_recall": self._average(evidence_values),
                "document_recall": (
                    self._average(document_values) if document_values else None
                ),
                "answer_accuracy": (
                    self._average(answer_values) if answer_values else None
                ),
                "average_response_time_ms": self._average(response_values),
                "p95_response_time_ms": percentile(response_values, 95),
            },
            "cases": case_results,
        }

    def _reranker(
        self,
        enabled: bool,
        cache: dict[
            tuple[str, tuple[str, ...]],
            tuple[list[float], float],
        ],
    ) -> Reranker | CachedEvaluationReranker:
        if enabled and self.service.reranker.enabled:
            return CachedEvaluationReranker(self.service.reranker, cache)
        settings = replace(self.service.settings, reranker_enabled=enabled)
        reranker = Reranker(settings)
        return CachedEvaluationReranker(reranker, cache) if enabled else reranker

    @staticmethod
    def _average(values: list[float]) -> float:
        return sum(values) / len(values) if values else 0.0

    @staticmethod
    def _choose_best(configurations: list[dict[str, Any]]) -> dict[str, str] | None:
        if not configurations:
            return None
        by_recall = max(
            configurations,
            key=lambda item: (
                item["metrics"]["retrieval_recall"],
                -item["metrics"]["average_response_time_ms"],
            ),
        )
        by_time = min(
            configurations,
            key=lambda item: item["metrics"]["average_response_time_ms"],
        )
        recommended = max(
            configurations,
            key=lambda item: (
                item["metrics"]["retrieval_recall"],
                item["metrics"]["evidence_recall"],
                -item["metrics"]["average_response_time_ms"],
            ),
        )
        return {
            "recommended": recommended["config_id"],
            "by_retrieval_recall": by_recall["config_id"],
            "by_response_time": by_time["config_id"],
        }
