from __future__ import annotations

import argparse
import json
import statistics
import time
import uuid
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.core.config import get_settings
from backend.rag.rerank import Reranker

from .metrics import percentile, retrieval_at_k
from .run_eval import _local_model_path, load_dataset


EVALUATION_ROOT = Path(__file__).resolve().parent


def _average(values: list[float]) -> float:
    return round(statistics.fmean(values), 4) if values else 0.0


def _retrieval_quality(
    rows: list[dict[str, Any]],
    cases_by_question: dict[str, Any],
    k: int,
) -> dict[str, float]:
    metrics = [
        retrieval_at_k(
            row["retrieved_chunks"],
            cases_by_question[row["question"]].expected_chunks,
            cases_by_question[row["question"]].source_documents,
            k,
        )
        for row in rows
    ]
    return {
        "recall_at_k": _average(
            [
                item["recall_at_k"]
                for item in metrics
                if item["recall_at_k"] is not None
            ]
        ),
        "precision_at_k": _average(
            [
                item["precision_at_k"]
                for item in metrics
                if item["precision_at_k"] is not None
            ]
        ),
        "mrr": _average(
            [item["mrr"] for item in metrics if item["mrr"] is not None]
        ),
    }


def run_benchmark(
    result_path: Path,
    dataset_path: Path,
    *,
    sample_size: int,
    passage_counts: list[int],
) -> dict[str, Any]:
    payload = json.loads(result_path.read_text(encoding="utf-8"))
    cases = load_dataset(dataset_path)
    cases_by_question = {case.question: case for case in cases}
    optimized = next(
        (
            experiment
            for experiment in payload["experiments"]
            if experiment["name"] == "optimized"
        ),
        None,
    )
    if not optimized:
        raise ValueError("保存结果中没有 optimized 实验")
    maximum = max(passage_counts)
    categories = sorted({row["category"] for row in optimized["cases"]})
    per_category = max(1, (max(1, sample_size) + len(categories) - 1) // len(categories))
    counts: dict[str, int] = {}
    rows: list[dict[str, Any]] = []
    for row in optimized["cases"]:
        if len(row["retrieved_chunks"]) < maximum:
            continue
        category = row["category"]
        if counts.get(category, 0) >= per_category:
            continue
        rows.append(row)
        counts[category] = counts.get(category, 0) + 1
        if len(rows) >= max(1, sample_size):
            break
    if not rows:
        raise ValueError(
            f"保存结果中没有至少包含 {maximum} 个切块的样本"
        )

    settings = get_settings()
    benchmark_settings = replace(
        settings,
        reranker_enabled=True,
        reranker_model=_local_model_path(settings, settings.reranker_model),
    )
    reranker = Reranker(benchmark_settings)
    reranker.score("预热查询", ["预热文本"])

    timing: dict[str, dict[str, float]] = {}
    for passage_count in passage_counts:
        elapsed_values: list[float] = []
        for row in rows:
            passages = [
                item["content"]
                for item in row["retrieved_chunks"][:passage_count]
            ]
            started = time.perf_counter()
            reranker.score(row["question"], passages)
            elapsed_values.append((time.perf_counter() - started) * 1000)
        timing[str(passage_count)] = {
            "average_ms": round(statistics.fmean(elapsed_values), 2),
            "p95_ms": round(percentile(elapsed_values, 95), 2),
        }

    result = {
        "run_id": str(uuid.uuid4()),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "source_result": str(result_path),
        "dataset": str(dataset_path),
        "sample_size": len(rows),
        "device": benchmark_settings.reranker_device,
        "model": benchmark_settings.reranker_model,
        "max_length": benchmark_settings.reranker_max_length,
        "batch_size": benchmark_settings.reranker_batch_size,
        "timing": timing,
        "stored_result_truncation_quality": {
            str(k): _retrieval_quality(
                optimized["cases"],
                cases_by_question,
                k,
            )
            for k in passage_counts
        },
        "quality_note": (
            "质量指标来自已保存Top-6结果的前K截断，用于选择上下文数量；"
            "它不等同于重新以reranker_top_n=K执行完整召回。"
        ),
    }
    output_path = (
        EVALUATION_ROOT
        / "results"
        / f"reranker_benchmark_{result['run_id']}.json"
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    result["artifact"] = str(output_path)
    output_path.write_text(
        json.dumps(result, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return result


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Benchmark local BGE Reranker without loading BGE embeddings"
    )
    parser.add_argument("--result", type=Path, required=True)
    parser.add_argument(
        "--dataset",
        type=Path,
        default=EVALUATION_ROOT / "datasets" / "ai_rag_eval_v2.json",
    )
    parser.add_argument("--sample-size", type=int, default=16)
    parser.add_argument(
        "--passage-counts",
        type=int,
        nargs="+",
        default=[4, 6],
    )
    args = parser.parse_args()
    result = run_benchmark(
        args.result.resolve(),
        args.dataset.resolve(),
        sample_size=args.sample_size,
        passage_counts=sorted(set(args.passage_counts)),
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
