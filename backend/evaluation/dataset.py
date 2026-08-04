from __future__ import annotations

import json
from pathlib import Path

from .models import RAGEvaluationCase


DATASET_DIR = Path(__file__).resolve().parent / "test_dataset"


def dataset_path(name: str) -> Path:
    if not name.replace("-", "").replace("_", "").isalnum():
        raise ValueError("评测集名称只能包含字母、数字、下划线和连字符")
    return DATASET_DIR / f"{name}.jsonl"


def load_rag_dataset(name: str = "rag_evaluation_v1") -> list[RAGEvaluationCase]:
    path = dataset_path(name)
    if not path.exists():
        raise ValueError(f"评测集不存在：{name}")
    cases: list[RAGEvaluationCase] = []
    with path.open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                cases.append(RAGEvaluationCase.model_validate_json(line))
            except Exception as exc:
                raise ValueError(f"评测集 {name} 第 {line_number} 行格式错误：{exc}") from exc
    ids = [case.id for case in cases]
    if len(ids) != len(set(ids)):
        raise ValueError(f"评测集 {name} 存在重复 id")
    if not cases:
        raise ValueError(f"评测集 {name} 为空")
    return cases


def dataset_manifest(name: str = "rag_evaluation_v1") -> dict:
    cases = load_rag_dataset(name)
    return {
        "name": name,
        "format": "rag-evaluation-jsonl-v1",
        "count": len(cases),
        "categories": sorted({case.category for case in cases}),
        "answerable_count": sum(case.answerable for case in cases),
        "fields": list(RAGEvaluationCase.model_fields),
    }
