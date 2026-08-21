from __future__ import annotations

import hashlib
import json
import time
import uuid
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote

from backend.core.config import Settings
from backend.rag.pipeline import RAGService
from backend.service_api.schemas import EvidenceMetadata, RetrievalEvidence, RetrievalLatency, RetrievalQueryRequest, RetrievalQueryResponse, ServiceHealthResponse
from backend.service_api.response import redact_excerpt


class ExternalRetrievalService:
    """Tenant-safe adapter around the existing hybrid retriever."""

    def __init__(self, rag: RAGService, settings: Settings, logger):
        self.rag, self.settings, self.logger = rag, settings, logger

    @staticmethod
    def tenant_hash(tenant_id: str) -> str:
        return hashlib.sha256(tenant_id.encode()).hexdigest()[:16]

    def health(self) -> ServiceHealthResponse:
        stats = self.rag.db.statistics()
        ready = stats["documents"] > 0 and stats["chunks"] > 0
        return ServiceHealthResponse(status="ok" if ready else "degraded", service="enterprise-knowledge-copilot", version="3.2.0", retrieval_ready=ready, documents=stats["documents"], chunks=stats["chunks"])

    def _space_accessible(self, tenant: str, space: dict[str, Any] | None, user: str, groups: list[str]) -> bool:
        if not space or space.get("owner_id") != tenant or space.get("status") != "active":
            return False
        if space.get("visibility") == "public" or space.get("owner_user_id") == user:
            return True
        if self.rag.db.get_space_permission(space["id"], tenant, user, "__none__"):
            return True
        return any(self.rag.db.get_space_permission(space["id"], tenant, "__none__", group) for group in groups)

    @staticmethod
    def _document_accessible(doc: dict[str, Any], user: str, groups: list[str]) -> bool:
        level = doc.get("access_level") or "tenant"
        if level in {"tenant", "public"}:
            return True
        return level == "restricted" and (user in set(doc.get("allowed_users") or []) or bool(set(groups) & set(doc.get("allowed_groups") or [])))

    def _allowed_document_ids(self, p: RetrievalQueryRequest) -> list[str]:
        spaces = {x["id"]: x for x in self.rag.db.list_knowledge_spaces(p.tenant_id)}
        types, tags = set(p.filters.document_types), set(p.filters.tags)
        result = []
        for doc in self.rag.db.list_documents(self.settings.embedding_profile, owner_id=p.tenant_id):
            if doc.get("lifecycle_status") not in {None, "active"}:
                continue
            if not self._space_accessible(p.tenant_id, spaces.get(doc.get("space_id")), p.user_id, p.groups):
                continue
            if not self._document_accessible(doc, p.user_id, p.groups):
                continue
            if p.filters.service and doc.get("service_name") != p.filters.service:
                continue
            if types and (doc.get("document_type") or "general") not in types:
                continue
            if tags and not tags.issubset(set(doc.get("tags") or [])):
                continue
            result.append(doc["id"])
        return result

    @staticmethod
    def _excerpt(content: str, limit: int = 700) -> str:
        text = " ".join(content.split())
        return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"

    def query(self, p: RetrievalQueryRequest) -> RetrievalQueryResponse:
        started, query_id = time.perf_counter(), f"q_{uuid.uuid4().hex}"
        top_k = min(p.top_k or self.settings.knowledge_default_top_k, self.settings.knowledge_max_top_k)
        allowed_ids, trace = self._allowed_document_ids(p), {}
        try:
            hits = self.rag.retriever.search(p.query, top_k=top_k, document_ids=allowed_ids, candidate_limit=max(top_k * 4, 12), use_reranker=True, trace=trace) if allowed_ids else []
        except Exception as exc:
            raise RetrievalUnavailableError("The hybrid retriever is unavailable.") from exc
        allowed = set(allowed_ids)
        evidence = [RetrievalEvidence(chunk_id=h.chunk_id, document_id=h.document_id, title=h.document_name, quote=redact_excerpt(self._excerpt(h.content)), source_uri=f"knowledge://{quote(h.document_id, safe='')}#chunk={quote(h.chunk_id, safe='')}", score=max(0.0, min(1.0, h.score)), document_type=h.document_type, metadata=EvidenceMetadata(service=h.service_name, heading=h.heading, page_start=h.page_start, page_end=h.page_end, updated_at=h.source_updated_at, tags=h.tags or [], untrusted_retrieved_content=True)) for h in hits if h.document_id in allowed]
        warnings = ["extractive_answer"] if evidence else ["no_authorized_evidence"]
        answer = evidence[0].quote if evidence else "No authorized supporting evidence was found in the requested knowledge scope."
        total = int(round((time.perf_counter() - started) * 1000))
        retrieval = int(round(trace.get("retrieval_ms", total)))
        reranker = int(round(trace["reranker_ms"])) if "reranker_ms" in trace else None
        self._record_audit(p, query_id, len(evidence), total)
        self.logger.info("service_retrieval_completed", extra={"request_id": p.request_id, "query_id": query_id, "tenant_hash": self.tenant_hash(p.tenant_id), "top_k": top_k, "evidence_count": len(evidence), "retrieval_ms": retrieval, "reranker_ms": reranker, "elapsed_ms": total, "retrieval_version": self.settings.knowledge_retrieval_version})
        return RetrievalQueryResponse(query_id=query_id, request_id=p.request_id, retrieval_version=self.settings.knowledge_retrieval_version, tenant_id=p.tenant_id, answer=answer, evidence=evidence, latency_ms=total, latency=RetrievalLatency(total_ms=total, retrieval_ms=retrieval, reranker_ms=reranker), warnings=warnings)

    def _record_audit(self, p: RetrievalQueryRequest, query_id: str, count: int, total: int) -> None:
        self.rag.db.add_audit_log({"request_id": p.request_id, "actor_id": f"service:{p.user_id}", "tenant_id": p.tenant_id, "actor": "external-agent", "role": ",".join(p.groups[:5]) or "service", "action": "retrieval.query", "resource": query_id, "outcome": "success", "detail_json": json.dumps({"tenant_hash": self.tenant_hash(p.tenant_id), "evidence_count": count, "elapsed_ms": total}), "created_at": datetime.now(timezone.utc).isoformat()})


class RetrievalUnavailableError(RuntimeError):
    pass
