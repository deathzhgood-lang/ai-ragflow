from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


Identifier = str


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class RetrievalFilters(StrictModel):
    service: str | None = Field(default=None, min_length=1, max_length=120)
    document_types: list[str] = Field(default_factory=list, max_length=20)
    tags: list[str] = Field(default_factory=list, max_length=20)

    @field_validator("document_types", "tags")
    @classmethod
    def unique_non_empty(cls, values: list[str]) -> list[str]:
        cleaned = list(dict.fromkeys(item.strip() for item in values if item.strip()))
        if len(cleaned) != len(values):
            raise ValueError("values must be non-empty and unique")
        return cleaned


class RetrievalQueryRequest(StrictModel):
    query: str = Field(min_length=2, max_length=2000)
    tenant_id: Identifier = Field(min_length=1, max_length=120, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]*$")
    user_id: Identifier = Field(min_length=1, max_length=120, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:@+-]*$")
    groups: list[str] = Field(default_factory=list, max_length=50)
    filters: RetrievalFilters = Field(default_factory=RetrievalFilters)
    top_k: int | None = Field(default=None, ge=1, le=20)
    request_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]*$")

    @field_validator("groups")
    @classmethod
    def validate_groups(cls, values: list[str]) -> list[str]:
        cleaned = list(dict.fromkeys(item.strip() for item in values if item.strip()))
        if len(cleaned) != len(values):
            raise ValueError("groups must be non-empty and unique")
        if any(len(item) > 120 for item in cleaned):
            raise ValueError("group identifiers must not exceed 120 characters")
        return cleaned


class EvidenceMetadata(StrictModel):
    service: str | None = None
    heading: str | None = None
    page_start: int | None = None
    page_end: int | None = None
    updated_at: str | None = None
    tags: list[str] = Field(default_factory=list)
    untrusted_retrieved_content: Literal[True] = True


class RetrievalEvidence(StrictModel):
    chunk_id: str
    document_id: str
    title: str
    quote: str
    source_uri: str
    score: float = Field(ge=0, le=1)
    document_type: str
    metadata: EvidenceMetadata


class RetrievalLatency(StrictModel):
    total_ms: int = Field(ge=0)
    retrieval_ms: int = Field(ge=0)
    reranker_ms: int | None = Field(default=None, ge=0)


class RetrievalQueryResponse(StrictModel):
    query_id: str
    request_id: str
    retrieval_version: str
    tenant_id: str
    answer: str
    evidence: list[RetrievalEvidence]
    latency_ms: int = Field(ge=0)
    latency: RetrievalLatency
    warnings: list[str] = Field(default_factory=list)


class ServiceHealthResponse(StrictModel):
    status: Literal["ok", "degraded"]
    service: str
    version: str
    retrieval_ready: bool
    documents: int = Field(ge=0)
    chunks: int = Field(ge=0)


class ErrorDetail(StrictModel):
    code: str
    message: str
    retryable: bool
    request_id: str | None = None


class ErrorResponse(StrictModel):
    error: ErrorDetail
