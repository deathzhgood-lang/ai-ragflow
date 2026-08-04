import math
import re
from collections.abc import Sequence
from typing import Any


def keyword_coverage(text: str, keywords: list[str]) -> float:
    """Return the existing keyword-coverage score used by the evaluation pipeline."""
    normalized = re.sub(r"\s+", "", text).lower()
    if not keywords:
        return 1.0
    return sum(
        re.sub(r"\s+", "", word).lower() in normalized
        for word in keywords
    ) / len(keywords)


def keyword_group_coverage(text: str, keywords: Sequence[str]) -> float:
    """Measure required concept coverage with ``a|b`` as alternatives."""

    normalized = _normalize(text)
    if not keywords:
        return 1.0
    matched = 0
    for group in keywords:
        variants = [_normalize(item) for item in str(group).split("|") if item.strip()]
        matched += bool(variants and any(item in normalized for item in variants))
    return matched / len(keywords)


def _normalize(text: str) -> str:
    return re.sub(r"[^\w\u3400-\u9fff]+", "", str(text).lower())


def _hit_text(hit: dict[str, Any]) -> str:
    return "\n".join(
        str(hit.get(key) or "")
        for key in ("document_name", "heading", "content")
    )


def _matches_expected(
    hit: dict[str, Any],
    expected_chunks: Sequence[str],
    source_documents: Sequence[str],
) -> bool:
    haystack = _normalize(_hit_text(hit))
    if expected_chunks:
        return any(
            any(
                _normalize(variant) in haystack
                for variant in str(anchor).split("|")
                if variant.strip()
            )
            for anchor in expected_chunks
        )
    expected_names = {_normalize(name) for name in source_documents}
    return _normalize(str(hit.get("document_name") or "")) in expected_names


def retrieval_at_k(
    retrieved_chunks: Sequence[dict[str, Any]],
    expected_chunks: Sequence[str],
    source_documents: Sequence[str],
    k: int,
) -> dict[str, float | None]:
    """Return Recall@K, Precision@K and MRR from stable evidence anchors."""

    if not expected_chunks and not source_documents:
        return {"recall_at_k": None, "precision_at_k": None, "mrr": None}

    selected = list(retrieved_chunks[: max(1, k)])
    flags = [
        _matches_expected(hit, expected_chunks, source_documents)
        for hit in selected
    ]
    if expected_chunks:
        matched_labels = {
            anchor
            for anchor in expected_chunks
            if any(
                any(
                    _normalize(variant) in _normalize(_hit_text(hit))
                    for variant in str(anchor).split("|")
                    if variant.strip()
                )
                for hit in selected
            )
        }
        recall = len(matched_labels) / len(expected_chunks)
    else:
        expected_names = {_normalize(name) for name in source_documents}
        found_names = {
            _normalize(str(hit.get("document_name") or ""))
            for hit in selected
        }
        recall = len(expected_names & found_names) / len(expected_names)

    precision = sum(flags) / len(selected) if selected else 0.0
    first_rank = next((index for index, relevant in enumerate(flags, 1) if relevant), None)
    return {
        "recall_at_k": recall,
        "precision_at_k": precision,
        "mrr": 1.0 / first_rank if first_rank else 0.0,
    }


def extract_citations(answer: str) -> list[int]:
    return [int(value) for value in re.findall(r"\[(\d+)\]", answer or "")]


def citation_accuracy(
    answer: str,
    retrieved_chunks: Sequence[dict[str, Any]],
    expected_chunks: Sequence[str],
    source_documents: Sequence[str],
) -> float:
    """Score whether emitted citation indices point to labelled evidence."""

    # This deterministic metric evaluates evidence mapping, not claim-level
    # entailment. Repeating the same source marker should not change its weight.
    citations = list(dict.fromkeys(extract_citations(answer)))
    if not citations:
        return 0.0
    correct = 0
    for citation in citations:
        if 1 <= citation <= len(retrieved_chunks):
            correct += _matches_expected(
                retrieved_chunks[citation - 1],
                expected_chunks,
                source_documents,
            )
    return correct / len(citations)


def _content_units(text: str) -> set[str]:
    """Extract deterministic lexical units for a Chinese-friendly recall proxy."""

    units: set[str] = set()
    for token in re.findall(
        r"[A-Za-z][A-Za-z0-9_.+/@-]*|\d+(?:\.\d+)?%?|[\u3400-\u9fff]{2,}",
        text or "",
    ):
        lowered = token.lower()
        if re.fullmatch(r"[\u3400-\u9fff]{2,}", lowered):
            units.update(
                lowered[index : index + 2]
                for index in range(max(1, len(lowered) - 1))
            )
        else:
            units.add(lowered)
    return units


def answer_completeness(answer: str, expected_answer: str) -> float:
    """Lexical recall of the reference answer, used as a reproducible proxy."""

    expected = _content_units(expected_answer)
    if not expected:
        return 1.0
    actual = _content_units(answer)
    return len(expected & actual) / len(expected)


REFUSAL_PATTERNS = (
    "根据当前知识库无法确定",
    "没有检索到足够",
    "证据不足",
    "无法从当前知识库",
    "当前知识库中没有",
    "不能确定",
    "无法确定",
)


def is_refusal(answer: str) -> bool:
    normalized = re.sub(r"\s+", "", answer or "")
    return any(pattern in normalized for pattern in REFUSAL_PATTERNS)


def document_recall(retrieved_names: list[str], relevant_names: list[str]) -> float | None:
    if not relevant_names:
        return None
    normalized = {name.strip().lower() for name in retrieved_names}
    return sum(name.strip().lower() in normalized for name in relevant_names) / len(relevant_names)


def percentile(values: list[float], percentile_value: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    ratio = max(0.0, min(100.0, percentile_value)) / 100.0
    index = max(0, min(len(ordered) - 1, math.ceil(ratio * len(ordered)) - 1))
    return ordered[index]
