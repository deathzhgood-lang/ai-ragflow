from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
import urllib.error
import urllib.request
import uuid
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


EVALUATION_ROOT = Path(__file__).resolve().parent
DEFAULT_DATASET = EVALUATION_ROOT / "datasets" / "ai_authority_eval_v1.json"
DEFAULT_OUTPUT_DIR = EVALUATION_ROOT / "results"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def percentile(values: list[float], percent: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = (len(ordered) - 1) * percent / 100
    lower = int(index)
    upper = min(lower + 1, len(ordered) - 1)
    weight = index - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight


def load_dataset(path: Path) -> list[dict[str, Any]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, list) or not payload:
        raise ValueError("专项评测集必须是非空 JSON 数组")
    required = {
        "case_id",
        "domain",
        "question",
        "category",
        "expected_answer",
        "source_documents",
        "expected_chunks",
        "keywords",
    }
    seen: set[str] = set()
    for index, case in enumerate(payload, 1):
        if not isinstance(case, dict):
            raise ValueError(f"第 {index} 条评测数据不是对象")
        missing = required - case.keys()
        if missing:
            raise ValueError(f"第 {index} 条缺少字段：{', '.join(sorted(missing))}")
        if case["case_id"] in seen:
            raise ValueError(f"重复 case_id：{case['case_id']}")
        seen.add(case["case_id"])
        if not case["source_documents"]:
            raise ValueError(f"{case['case_id']} 必须标注至少一个权威来源")
    return payload


def post_search(api_base: str, question: str, top_k: int, timeout: int) -> dict[str, Any]:
    body = json.dumps(
        {"query": question, "top_k": top_k},
        ensure_ascii=False,
    ).encode("utf-8")
    request = urllib.request.Request(
        f"{api_base.rstrip('/')}/api/search",
        data=body,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def normalize(value: str) -> str:
    return "".join(value.lower().split())


def evaluate_case(case: dict[str, Any], response: dict[str, Any], top_k: int) -> dict[str, Any]:
    hits = list(response.get("results") or [])[:top_k]
    expected_documents = set(case["source_documents"])
    retrieved_documents = [hit.get("document_name", "") for hit in hits]
    unique_retrieved = set(retrieved_documents)
    matched_documents = sorted(expected_documents & unique_retrieved)

    source_recall = len(matched_documents) / len(expected_documents)
    source_precision = (
        sum(name in expected_documents for name in retrieved_documents) / len(hits)
        if hits
        else 0.0
    )
    first_relevant_rank = next(
        (index for index, name in enumerate(retrieved_documents, 1) if name in expected_documents),
        None,
    )

    searchable_hits = [
        normalize(f"{hit.get('heading') or ''}\n{hit.get('content') or ''}")
        for hit in hits
    ]
    anchors = case["expected_chunks"]
    matched_anchors = [
        anchor
        for anchor in anchors
        if any(normalize(anchor) in content for content in searchable_hits)
    ]
    anchor_recall = len(matched_anchors) / len(anchors) if anchors else None

    return {
        **case,
        "retrieved_chunks": hits,
        "retrieval_scores": [
            {
                "chunk_id": hit.get("chunk_id"),
                "document_name": hit.get("document_name"),
                "final": hit.get("score"),
                "dense": hit.get("semantic_score"),
                "bm25": hit.get("keyword_score"),
                "reranker": hit.get("rerank_score"),
            }
            for hit in hits
        ],
        "plan": response.get("plan"),
        "latency_ms": float(response.get("elapsed_ms") or 0),
        "metrics": {
            "source_recall_at_k": round(source_recall, 4),
            "source_precision_at_k": round(source_precision, 4),
            "mrr": round(1 / first_relevant_rank, 4) if first_relevant_rank else 0.0,
            "anchor_recall_at_k": round(anchor_recall, 4) if anchor_recall is not None else None,
            "all_sources_retrieved": source_recall == 1.0,
        },
        "matched_documents": matched_documents,
        "missing_documents": sorted(expected_documents - unique_retrieved),
        "matched_anchors": matched_anchors,
        "missing_anchors": [anchor for anchor in anchors if anchor not in matched_anchors],
    }


def aggregate(rows: list[dict[str, Any]], top_k: int) -> dict[str, Any]:
    def average(metric: str) -> float | None:
        values = [row["metrics"][metric] for row in rows if row["metrics"].get(metric) is not None]
        return round(statistics.fmean(values), 4) if values else None

    latencies = [row["latency_ms"] for row in rows]
    return {
        f"source_recall_at_{top_k}": average("source_recall_at_k"),
        f"source_precision_at_{top_k}": average("source_precision_at_k"),
        "mrr": average("mrr"),
        f"anchor_recall_at_{top_k}": average("anchor_recall_at_k"),
        "full_source_hit_rate": round(
            sum(row["metrics"]["all_sources_retrieved"] for row in rows) / len(rows),
            4,
        ),
        "average_latency_ms": round(statistics.fmean(latencies), 2),
        "p95_latency_ms": round(percentile(latencies, 95), 2),
    }


def write_markdown(result: dict[str, Any], path: Path) -> None:
    top_k = result["top_k"]
    metrics = result["metrics"]
    recall_key = f"source_recall_at_{top_k}"
    precision_key = f"source_precision_at_{top_k}"
    anchor_key = f"anchor_recall_at_{top_k}"
    lines = [
        "# 权威知识库在线检索专项评测",
        "",
        f"- 运行 ID：`{result['run_id']}`",
        f"- 评测时间：{result['finished_at']}",
        f"- 数据集：`{result['dataset']}`",
        f"- 运行档位：`{result['profile_name']}`",
        f"- 检索模式：{result['runtime'].get('retrieval_mode', '-')}",
        f"- 重排器：{'开启' if result['runtime'].get('reranker_enabled') else '关闭'}",
        f"- 问题数：{result['question_count']}",
        f"- 在线知识库文档数：{result['document_count']}",
        f"- Top-K：{top_k}",
        "",
        "## 总体指标",
        "",
        "| 指标 | 结果 |",
        "|---|---:|",
        f"| Source Recall@{top_k} | {metrics[recall_key]:.4f} |",
        f"| Source Precision@{top_k} | {metrics[precision_key]:.4f} |",
        f"| MRR | {metrics['mrr']:.4f} |",
        f"| Anchor Recall@{top_k} | {metrics[anchor_key]:.4f} |",
        f"| 全来源命中率 | {metrics['full_source_hit_rate']:.4f} |",
        f"| 平均检索延迟 | {metrics['average_latency_ms']:.2f} ms |",
        f"| P95 检索延迟 | {metrics['p95_latency_ms']:.2f} ms |",
        "",
        "## 分领域指标",
        "",
        f"| 领域 | 数量 | Recall@{top_k} | MRR | Anchor Recall@{top_k} | 平均延迟(ms) |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for domain, domain_metrics in result["domain_metrics"].items():
        lines.append(
            f"| {domain} | {domain_metrics['count']} | "
            f"{domain_metrics[recall_key]:.4f} | {domain_metrics['mrr']:.4f} | "
            f"{domain_metrics[anchor_key]:.4f} | {domain_metrics['average_latency_ms']:.2f} |"
        )

    lines.extend(["", "## 未完全命中的案例", ""])
    failures = [row for row in result["cases"] if not row["metrics"]["all_sources_retrieved"]]
    if not failures:
        lines.append("全部问题都在 Top-K 内命中了标注的权威来源。")
    else:
        for row in failures:
            lines.append(
                f"- `{row['case_id']}` {row['question']}  "
                f"缺失来源：{', '.join(row['missing_documents'])}"
            )

    lines.extend(["", "## 低排序或证据锚点不足案例", ""])
    weak_rows = sorted(
        result["cases"],
        key=lambda row: (
            row["metrics"]["mrr"],
            row["metrics"]["anchor_recall_at_k"] or 0,
        ),
    )[:8]
    for row in weak_rows:
        lines.append(
            f"- `{row['case_id']}` MRR={row['metrics']['mrr']:.4f}，"
            f"Anchor Recall={row['metrics']['anchor_recall_at_k']:.4f}：{row['question']}"
        )

    lines.extend(
        [
            "",
            "## 指标口径",
            "",
            f"- Source Recall@{top_k}：Top-{top_k} 覆盖标注权威来源的比例。",
            f"- Source Precision@{top_k}：Top-{top_k} 结果中来自标注权威来源的切块比例。",
            "- MRR：第一条标注权威来源结果排名的倒数。",
            f"- Anchor Recall@{top_k}：Top-{top_k} 正文覆盖标注证据短语的比例。",
            "- 本报告只测当前在线索引的检索效果，不调用本地生成模型，因此可将检索问题与生成问题分开定位。",
        ]
    )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def list_document_names(api_base: str, timeout: int) -> set[str]:
    with urllib.request.urlopen(f"{api_base.rstrip('/')}/api/documents", timeout=timeout) as response:
        payload = json.loads(response.read().decode("utf-8"))
    return {item["name"] for item in payload}


def get_health(api_base: str, timeout: int) -> dict[str, Any]:
    with urllib.request.urlopen(f"{api_base.rstrip('/')}/api/health", timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def run(args: argparse.Namespace) -> dict[str, Any]:
    cases = load_dataset(args.dataset.resolve())
    if args.case_id:
        selected_ids = set(args.case_id)
        cases = [case for case in cases if case["case_id"] in selected_ids]
        missing_ids = sorted(selected_ids - {case["case_id"] for case in cases})
        if missing_ids:
            raise ValueError("专项评测集缺少 case_id：" + ", ".join(missing_ids))
    if args.limit:
        cases = cases[: args.limit]
    runtime = get_health(args.api_base, args.timeout)
    available_documents = list_document_names(args.api_base, args.timeout)
    expected_documents = {name for case in cases for name in case["source_documents"]}
    missing = sorted(expected_documents - available_documents)
    if missing:
        raise ValueError("在线知识库缺少评测来源：" + ", ".join(missing))

    rows: list[dict[str, Any]] = []
    started_at = utc_now()
    started = time.perf_counter()
    for index, case in enumerate(cases, 1):
        response = post_search(args.api_base, case["question"], args.top_k, args.timeout)
        row = evaluate_case(case, response, args.top_k)
        rows.append(row)
        print(
            f"[{index:02d}/{len(cases):02d}] {case['case_id']} "
            f"recall={row['metrics']['source_recall_at_k']:.2f} "
            f"mrr={row['metrics']['mrr']:.2f} "
            f"latency={row['latency_ms']:.0f}ms",
            flush=True,
        )

    by_domain: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        by_domain[row["domain"]].append(row)
    domain_metrics = {}
    for domain, domain_rows in sorted(by_domain.items()):
        domain_metrics[domain] = {"count": len(domain_rows), **aggregate(domain_rows, args.top_k)}

    run_id = f"authority-{datetime.now().strftime('%Y%m%d-%H%M%S')}-{str(uuid.uuid4())[:8]}"
    result = {
        "run_id": run_id,
        "dataset": str(args.dataset.resolve()),
        "api_base": args.api_base,
        "profile_name": args.profile_name,
        "runtime": runtime,
        "top_k": args.top_k,
        "question_count": len(rows),
        "document_count": len(available_documents),
        "domain_distribution": dict(Counter(row["domain"] for row in rows)),
        "started_at": started_at,
        "finished_at": utc_now(),
        "elapsed_ms": round((time.perf_counter() - started) * 1000, 2),
        "metrics": aggregate(rows, args.top_k),
        "domain_metrics": domain_metrics,
        "cases": rows,
    }
    args.output_dir.mkdir(parents=True, exist_ok=True)
    json_path = args.output_dir / f"{run_id}.json"
    markdown_path = args.output_dir / f"{run_id}.md"
    latest_path = EVALUATION_ROOT / "authority_report.md"
    result["artifacts"] = {
        "json": str(json_path),
        "markdown": str(markdown_path),
        "latest_markdown": str(latest_path),
    }
    json_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    write_markdown(result, markdown_path)
    write_markdown(result, latest_path)
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run online authoritative-source retrieval evaluation")
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--api-base", default="http://127.0.0.1:8000")
    parser.add_argument("--profile-name", default="current")
    parser.add_argument("--top-k", type=int, default=5, choices=range(1, 21))
    parser.add_argument("--timeout", type=int, default=120)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--case-id", action="append", default=None)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    args = parser.parse_args(argv)
    try:
        result = run(args)
    except (OSError, ValueError, json.JSONDecodeError, urllib.error.URLError) as exc:
        print(f"Authority evaluation failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result["artifacts"], ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
