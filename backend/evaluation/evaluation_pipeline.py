from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from .metrics import keyword_coverage

if TYPE_CHECKING:
    from backend.rag.pipeline import RAGService


EVALUATION_DIR = Path(__file__).resolve().parent / "test_dataset"
DEFAULT_SET = EVALUATION_DIR / "ai_standard_v1.jsonl"


@dataclass(frozen=True)
class EvaluationQuestion:
    id: str
    category: str
    difficulty: str
    question: str
    expected_answer: str
    expected_keywords: list[str]


def load_evaluation_set(path: Path = DEFAULT_SET) -> list[EvaluationQuestion]:
    questions: list[EvaluationQuestion] = []
    with path.open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                questions.append(EvaluationQuestion(**json.loads(line)))
            except (TypeError, json.JSONDecodeError) as exc:
                raise ValueError(f"评测集第 {line_number} 行格式错误: {exc}") from exc
    ids = [item.id for item in questions]
    if len(ids) != len(set(ids)):
        raise ValueError("评测集存在重复 id")
    return questions


def run_evaluation(
    service: "RAGService",
    *,
    limit: int | None = None,
    category: str | None = None,
    generate_answers: bool = False,
    owner_id: str = "local-demo",
) -> dict:
    questions = load_evaluation_set()
    if category:
        questions = [item for item in questions if item.category == category]
    if limit:
        questions = questions[:limit]

    rows: list[dict] = []
    started = time.perf_counter()
    for item in questions:
        item_started = time.perf_counter()
        if generate_answers:
            answer, hits, grounded, mode, plan = service.chat_detailed(
                item.question,
                [],
                owner_id=owner_id,
            )
        else:
            hits, plan = service.search_with_plan(
                item.question,
                owner_id=owner_id,
            )
            answer, grounded, mode = "", bool(hits), "retrieval-only"
        evidence = "\n".join(hit.content for hit in hits)
        rows.append(
            {
                "id": item.id,
                "category": item.category,
                "question": item.question,
                "route": plan.route,
                "top_k": plan.top_k,
                "retrieval_keyword_coverage": round(keyword_coverage(evidence, item.expected_keywords), 4),
                "answer_keyword_coverage": round(keyword_coverage(answer, item.expected_keywords), 4) if answer else None,
                "grounded": grounded,
                "mode": mode,
                "source_count": len(hits),
                "elapsed_ms": round((time.perf_counter() - item_started) * 1000),
            }
        )
    count = len(rows)
    return {
        "set": "ai_standard_v1",
        "question_count": count,
        "retrieval_keyword_coverage": round(sum(row["retrieval_keyword_coverage"] for row in rows) / count, 4) if count else 0.0,
        "answer_keyword_coverage": round(
            sum(row["answer_keyword_coverage"] or 0 for row in rows) / count, 4
        ) if count and generate_answers else None,
        "grounded_rate": round(sum(bool(row["grounded"]) for row in rows) / count, 4) if count else 0.0,
        "elapsed_ms": round((time.perf_counter() - started) * 1000),
        "results": rows,
    }
