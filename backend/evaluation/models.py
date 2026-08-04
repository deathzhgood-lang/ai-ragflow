from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, model_validator


class RAGEvaluationCase(BaseModel):
    """Stable, chunk-strategy-independent evaluation case."""

    id: str = Field(min_length=1, max_length=100)
    category: str = Field(min_length=1, max_length=100)
    question: str = Field(min_length=1, max_length=4000)
    ground_truth: str = Field(min_length=1, max_length=12000)
    expected_keywords: list[str] = Field(min_length=1)
    evidence_keywords: list[str] = Field(default_factory=list)
    relevant_document_names: list[str] = Field(default_factory=list)
    answerable: bool = True
    metadata: dict[str, Any] = Field(default_factory=dict)


class ChunkExperimentConfig(BaseModel):
    chunk_size: int = Field(default=900, ge=300, le=4000)
    chunk_overlap: int = Field(default=120, ge=0, le=1000)

    @model_validator(mode="after")
    def validate_overlap(self):
        if self.chunk_overlap >= self.chunk_size:
            raise ValueError("chunk_overlap 必须小于 chunk_size")
        return self


class RAGExperimentRequest(BaseModel):
    dataset: str = Field(default="rag_evaluation_v1", pattern=r"^[a-zA-Z0-9_-]+$")
    chunk_configs: list[ChunkExperimentConfig] = Field(
        default_factory=lambda: [ChunkExperimentConfig()]
    )
    top_ks: list[int] = Field(default_factory=lambda: [3, 6])
    rerank_options: list[bool] = Field(default_factory=lambda: [False, True])
    document_ids: list[str] | None = None
    case_ids: list[str] | None = None
    limit: int | None = Field(default=None, ge=1, le=500)
    generate_answers: bool = False
    persist: bool = True

    @model_validator(mode="after")
    def validate_matrix(self):
        self.top_ks = sorted(set(self.top_ks))
        self.rerank_options = list(dict.fromkeys(self.rerank_options))
        if self.case_ids:
            self.case_ids = list(dict.fromkeys(self.case_ids))
        if not self.chunk_configs:
            raise ValueError("至少提供一组 chunk 配置")
        if not self.top_ks or any(value < 1 or value > 20 for value in self.top_ks):
            raise ValueError("top_ks 必须位于 1 到 20")
        if not self.rerank_options:
            raise ValueError("rerank_options 不能为空")
        matrix_size = len(self.chunk_configs) * len(self.top_ks) * len(self.rerank_options)
        if matrix_size > 32:
            raise ValueError("单次实验最多运行 32 组配置")
        return self
