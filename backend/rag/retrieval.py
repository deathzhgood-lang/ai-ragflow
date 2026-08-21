from __future__ import annotations

import math
import re
import time
from dataclasses import dataclass
from difflib import SequenceMatcher

from backend.database.sqlite import Database
from .embedding import EmbeddingClient, lexical_tokens
from .rerank import Reranker
from .vector_store import VectorStore


@dataclass
class SearchHit:
    chunk_id: str
    document_id: str
    document_name: str
    chunk_index: int
    heading: str | None
    page_start: int | None
    page_end: int | None
    content: str
    score: float
    semantic_score: float
    keyword_score: float
    rerank_score: float | None = None
    space_id: str | None = None
    space_name: str | None = None
    document_version: str | None = None
    author: str | None = None
    source_updated_at: str | None = None
    lifecycle_status: str | None = None
    document_type: str = "general"
    service_name: str | None = None
    tags: list[str] | None = None


def _bm25_ranking(query: str, chunks: list[dict], limit: int) -> list[tuple[str, float]]:
    """对当前知识库计算 BM25；中小型 Demo 无需额外全文检索服务。"""
    if not chunks:
        return []
    tokenized = [(chunk["id"], lexical_tokens(chunk["content"])) for chunk in chunks]
    query_terms = set(lexical_tokens(query))
    if not query_terms:
        return []

    document_frequency = {term: 0 for term in query_terms}
    for _, tokens in tokenized:
        present = set(tokens)
        for term in query_terms:
            if term in present:
                document_frequency[term] += 1

    total = len(tokenized)
    average_length = sum(len(tokens) for _, tokens in tokenized) / max(1, total)
    row_lookup = chunks_by_id(chunks)
    k1, b = 1.5, 0.75
    scored: list[tuple[str, float]] = []
    for chunk_id, tokens in tokenized:
        if not tokens:
            continue
        counts: dict[str, int] = {}
        for token in tokens:
            if token in query_terms:
                counts[token] = counts.get(token, 0) + 1
        score = 0.0
        for term in query_terms:
            frequency = counts.get(term, 0)
            if not frequency:
                continue
            frequency_docs = document_frequency[term]
            inverse_frequency = math.log(1.0 + (total - frequency_docs + 0.5) / (frequency_docs + 0.5))
            denominator = frequency + k1 * (1.0 - b + b * len(tokens) / max(1.0, average_length))
            score += inverse_frequency * frequency * (k1 + 1.0) / denominator
        if query.strip().lower() in row_lookup[chunk_id]["content"].lower():
            score *= 1.12
        if score > 0:
            scored.append((chunk_id, score))

    scored.sort(key=lambda item: item[1], reverse=True)
    selected = scored[:limit]
    maximum = selected[0][1] if selected else 1.0
    return [(chunk_id, score / maximum) for chunk_id, score in selected]


def chunks_by_id(chunks: list[dict]) -> dict[str, dict]:
    return {chunk["id"]: chunk for chunk in chunks}


def _normalized_content(text: str) -> str:
    return re.sub(r"[^\w\u4e00-\u9fff]+", "", text.lower())


def _is_near_duplicate(hit: SearchHit, selected: list[SearchHit]) -> bool:
    current = _normalized_content(hit.content)
    if len(current) < 80:
        return False
    for existing in selected:
        if existing.document_id != hit.document_id:
            continue
        previous = _normalized_content(existing.content)
        shorter, longer = sorted((current, previous), key=len)
        if shorter in longer and len(shorter) / max(1, len(longer)) >= 0.72:
            return True
        if SequenceMatcher(None, current, previous, autojunk=False).ratio() >= 0.78:
            return True
    return False


class Retriever:
    def __init__(
        self,
        db: Database,
        embeddings: EmbeddingClient,
        vectors: VectorStore,
        reranker: Reranker,
        profile: str,
    ):
        self.db = db
        self.embeddings = embeddings
        self.vectors = vectors
        self.reranker = reranker
        self.profile = profile

    def search(
        self,
        query: str,
        top_k: int = 6,
        document_ids: list[str] | None = None,
        alternate_queries: list[str] | None = None,
        candidate_limit: int | None = None,
        use_reranker: bool | None = None,
        trace: dict[str, float] | None = None,
    ) -> list[SearchHit]:
        retrieval_started = time.perf_counter()
        queries = list(dict.fromkeys(item.strip() for item in [query, *(alternate_queries or [])] if item.strip()))[:5]
        rerank_enabled = self.reranker.enabled and use_reranker is not False
        recall_limit = candidate_limit or max(self.reranker.settings.retrieval_candidate_limit, top_k * 4)
        all_chunks = self.db.chunks_for_profile(self.profile, document_ids)
        if not all_chunks:
            return []

        dense_vectors = self.embeddings.embed(queries)
        dense_rankings = [
            self.vectors.search(vector, limit=recall_limit, document_ids=document_ids)
            for vector in dense_vectors
        ]
        keyword_rankings = [_bm25_ranking(item, all_chunks, recall_limit) for item in queries]
        rankings = dense_rankings + keyword_rankings

        semantic_scores: dict[str, float] = {}
        for ranking in dense_rankings:
            for chunk_id, score in ranking:
                semantic_scores[chunk_id] = max(semantic_scores.get(chunk_id, 0.0), max(0.0, min(1.0, score)))
        keyword_scores: dict[str, float] = {}
        for ranking in keyword_rankings:
            for chunk_id, score in ranking:
                keyword_scores[chunk_id] = max(keyword_scores.get(chunk_id, 0.0), score)

        # Reciprocal Rank Fusion 对不同查询、不同分数尺度更加稳定。
        rrf_constant = 60.0
        fusion_scores: dict[str, float] = {}
        for ranking in rankings:
            for rank, (chunk_id, _score) in enumerate(ranking, start=1):
                fusion_scores[chunk_id] = fusion_scores.get(chunk_id, 0.0) + 1.0 / (rrf_constant + rank)
        maximum_rrf = max(fusion_scores.values(), default=1.0)
        normalized_fusion = {chunk_id: value / maximum_rrf for chunk_id, value in fusion_scores.items()}

        fused_ids = sorted(normalized_fusion, key=normalized_fusion.get, reverse=True)
        rerank_limit = max(top_k, self.reranker.settings.reranker_top_n)
        selection_limit = rerank_limit if rerank_enabled else top_k
        if len(queries) > 1:
            # 多查询不能只按总 RRF 分数截断，否则同时匹配多条通用查询的片段
            # 会挤掉只与某个子问题高度相关的证据。先为每个改写查询保留一条，
            # 再用融合排名补足重排候选。
            candidate_ids: list[str] = []
            query_order = [*range(1, len(queries)), 0]
            for query_index in query_order:
                preferred = keyword_rankings[query_index] or dense_rankings[query_index]
                selected_id = next(
                    (chunk_id for chunk_id, _score in preferred if chunk_id not in candidate_ids),
                    None,
                )
                if selected_id:
                    candidate_ids.append(selected_id)
            for chunk_id in fused_ids:
                if chunk_id not in candidate_ids:
                    candidate_ids.append(chunk_id)
                if len(candidate_ids) >= selection_limit:
                    break
            candidate_ids = candidate_ids[:selection_limit]
        else:
            candidate_ids = fused_ids[:rerank_limit] if rerank_enabled else fused_ids[:recall_limit]
        rows = self.db.get_chunks_by_ids(candidate_ids)
        candidates = [chunk_id for chunk_id in candidate_ids if chunk_id in rows]
        rerank_scores: dict[str, float] = {}
        if rerank_enabled and candidates:
            reranker_started = time.perf_counter()
            scores = self.reranker.score(query, [rows[chunk_id]["content"] for chunk_id in candidates])
            rerank_scores = dict(zip(candidates, scores, strict=True))
            if trace is not None:
                trace["reranker_ms"] = (time.perf_counter() - reranker_started) * 1000

        hits: list[SearchHit] = []
        for chunk_id in candidates:
            row = rows[chunk_id]
            fusion_score = normalized_fusion[chunk_id]
            rerank_score = rerank_scores.get(chunk_id)
            final_score = (0.78 * rerank_score + 0.22 * fusion_score) if rerank_score is not None else fusion_score
            hits.append(
                SearchHit(
                    chunk_id=chunk_id,
                    document_id=row["document_id"],
                    document_name=row["document_name"],
                    chunk_index=row["chunk_index"],
                    heading=row["heading"],
                    page_start=row["page_start"],
                    page_end=row["page_end"],
                    content=row["content"],
                    score=round(final_score, 4),
                    semantic_score=round(semantic_scores.get(chunk_id, 0.0), 4),
                    keyword_score=round(keyword_scores.get(chunk_id, 0.0), 4),
                    rerank_score=round(rerank_score, 4) if rerank_score is not None else None,
                    space_id=row.get("space_id"),
                    space_name=row.get("space_name"),
                    document_version=row.get("document_version"),
                    author=row.get("author"),
                    source_updated_at=row.get("source_updated_at"),
                    lifecycle_status=row.get("lifecycle_status"),
                    document_type=row.get("document_type") or "general",
                    service_name=row.get("service_name"),
                    tags=self._decode_tags(row.get("tags_json")),
                )
            )
        hits.sort(key=lambda hit: hit.score, reverse=True)

        selected: list[SearchHit] = []
        per_document: dict[str, int] = {}
        for hit in hits:
            if per_document.get(hit.document_id, 0) >= max(2, top_k // 2 + 1):
                continue
            if any(
                existing.document_id == hit.document_id and abs(existing.chunk_index - hit.chunk_index) == 1
                for existing in selected
            ) and len(selected) >= top_k // 2:
                continue
            if _is_near_duplicate(hit, selected):
                continue
            selected.append(hit)
            per_document[hit.document_id] = per_document.get(hit.document_id, 0) + 1
            if len(selected) >= top_k:
                break
        if trace is not None:
            trace["retrieval_ms"] = (time.perf_counter() - retrieval_started) * 1000
        return selected

    @staticmethod
    def _decode_tags(raw: object) -> list[str]:
        if not raw:
            return []
        if isinstance(raw, list):
            return [str(item) for item in raw]
        try:
            import json

            value = json.loads(str(raw))
            return [str(item) for item in value] if isinstance(value, list) else []
        except (TypeError, ValueError):
            return []
