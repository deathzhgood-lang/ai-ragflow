from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def _metric(value: float | None) -> str:
    return "-" if value is None else f"{value:.4f}"


def write_experiment_artifacts(
    result: dict[str, Any],
    result_dir: Path,
) -> tuple[Path, Path]:
    result_dir.mkdir(parents=True, exist_ok=True)
    run_id = result["run_id"]
    json_path = result_dir / f"{run_id}.json"
    markdown_path = result_dir / f"{run_id}.md"

    json_path.write_text(
        json.dumps(result, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    lines = [
        f"# RAG 参数实验报告：{run_id}",
        "",
        f"- 数据集：`{result['dataset']}`",
        f"- 开始时间：{result['started_at']}",
        f"- 完成时间：{result['finished_at']}",
        f"- 文档数：{result['document_count']}",
        f"- 测试问题数：{result['question_count']}",
        f"- 是否生成答案：{'是' if result['generate_answers'] else '否（仅评测检索）'}",
        f"- 延迟口径：`{result['timing_mode']}`",
        "",
        "## 实验结果",
        "",
        "| 配置ID | chunk size | overlap | top-k | rerank | 切片数 | Retrieval Recall | Evidence Recall | Answer Accuracy | 平均耗时(ms) | P95(ms) |",
        "|---|---:|---:|---:|:---:|---:|---:|---:|---:|---:|---:|",
    ]
    for item in result["configurations"]:
        config = item["config"]
        metrics = item["metrics"]
        lines.append(
            "| {id} | {size} | {overlap} | {top_k} | {rerank} | {chunks} | "
            "{retrieval} | {evidence} | {accuracy} | {average:.2f} | {p95:.2f} |".format(
                id=item["config_id"],
                size=config["chunk_size"],
                overlap=config["chunk_overlap"],
                top_k=config["top_k"],
                rerank="开" if config["rerank"] else "关",
                chunks=item["chunk_count"],
                retrieval=_metric(metrics["retrieval_recall"]),
                evidence=_metric(metrics["evidence_recall"]),
                accuracy=_metric(metrics["answer_accuracy"]),
                average=metrics["average_response_time_ms"],
                p95=metrics["p95_response_time_ms"],
            )
        )

    best = result.get("best_configuration")
    if best:
        lines.extend(
            [
                "",
                "## 推荐配置",
                "",
                f"- 综合推荐：`{best['recommended']}`",
                f"- 最高检索召回：`{best['by_retrieval_recall']}`",
                f"- 最低平均耗时：`{best['by_response_time']}`",
            ]
        )

    warnings = result.get("parse_warnings") or []
    if warnings:
        lines.extend(["", "## 文档解析警告", ""])
        lines.extend(f"- {warning}" for warning in warnings)

    lines.extend(
        [
            "",
            "## 指标说明",
            "",
            "- Retrieval Recall：存在相关文档标注时按文档命中率计算，否则按证据关键词覆盖率计算。",
            "- Evidence Recall：检索片段对证据关键词的覆盖比例。",
            "- Answer Accuracy：启用答案生成后，模型回答对标准答案关键词的覆盖比例。",
            "- 响应时间：包含查询向量化、混合检索、可选重排，以及可选答案生成。",
            "",
            "> 每道题的检索片段、模型答案和明细指标保存在同名 JSON 文件中。",
        ]
    )
    markdown_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return json_path, markdown_path
