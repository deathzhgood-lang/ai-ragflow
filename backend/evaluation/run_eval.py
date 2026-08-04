from __future__ import annotations

import argparse
import hashlib
import json
import os
import statistics
import sys
import time
import uuid
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from backend.core.config import Settings, get_settings
from backend.database.sqlite import Database
from backend.rag.chunking import chunk_sections
from backend.rag.document_loader import ParserOptions, parse_document
from backend.rag.embedding import EmbeddingClient
from backend.rag.generation import answer_question
from backend.rag.rerank import Reranker
from backend.rag.retrieval import Retriever, SearchHit

from .experiment_runner import (
    InMemoryEvaluationDatabase,
    InMemoryEvaluationVectorStore,
)
from .metrics import (
    answer_completeness,
    citation_accuracy,
    extract_citations,
    is_refusal,
    keyword_group_coverage,
    percentile,
    retrieval_at_k,
)


EVALUATION_ROOT = Path(__file__).resolve().parent
DEFAULT_CONFIG = EVALUATION_ROOT / "config.yaml"
REQUIRED_CATEGORIES = {
    "基础事实查询",
    "概念解释",
    "多文档比较",
    "多跳推理",
    "长文档总结",
    "表格/OCR问题",
    "无答案拒答问题",
    "容易误召回的问题",
}
COMPLETED_GENERATION_MODES = {"api", "extractive-demo", "refusal"}
GENERATION_POLICY_VERSION = "concise-complete-v2"


def _evaluation_length_rule(case: "EvaluationCaseV2") -> str:
    if case.category in {"多文档比较", "多跳推理", "长文档总结"}:
        return "总计控制在 180 至 260 个汉字，最多 3 个要点"
    if case.category == "无答案拒答问题":
        return "总计不超过 100 个汉字"
    return "总计控制在 80 至 160 个汉字，优先使用一个完整段落"


def _evaluation_max_chars(case: "EvaluationCaseV2") -> int:
    if case.category in {"多文档比较", "多跳推理", "长文档总结"}:
        return 260
    if case.category == "无答案拒答问题":
        return 100
    return 160


def _evaluation_system_prompt(case: "EvaluationCaseV2") -> str:
    length_rule = _evaluation_length_rule(case)
    return f"""你是严谨的知识库问答助手，只能依据给定证据回答。
只回答问题直接要求的内容，不要因为提供了多条证据就扩展背景、建议、案例或相邻知识。
{length_rule}；在长度预算内覆盖必要结论并完整收尾，禁止输出半句话。
每个正文段落或列表项末尾必须引用 [n]，引用编号不得超过证据数量。
若证据只是主题相关但没有直接支持问题所问事实，必须明确回答“根据当前知识库无法确定”，不得猜测。
不要输出思考过程、参考资料列表或对评测任务的说明。"""


def _evaluation_question(case: "EvaluationCaseV2") -> str:
    return (
        f"{case.question}\n\n"
        "回答格式硬性要求："
        f"{_evaluation_length_rule(case)}；只选择直接回答本题所必需的证据，"
        "不要复述相邻知识，不要为了使用全部证据而扩展答案，完整回答后立即停止。"
    )


@dataclass(frozen=True)
class EvaluationCaseV2:
    question: str
    category: str
    expected_answer: str
    source_documents: list[str]
    expected_chunks: list[str]
    keywords: list[str]

    @property
    def answerable(self) -> bool:
        return bool(self.source_documents or self.expected_chunks)


@dataclass(frozen=True)
class ExperimentConfigV2:
    name: str
    chunk_size: int
    chunk_overlap: int
    top_k: int
    embedding_model: str
    reranker_enable: bool
    reranker_top_n: int

    @classmethod
    def from_dict(cls, name: str, payload: dict[str, Any]) -> "ExperimentConfigV2":
        required = {
            "chunk_size",
            "chunk_overlap",
            "top_k",
            "embedding_model",
            "reranker_enable",
            "reranker_top_n",
        }
        missing = sorted(required - payload.keys())
        if missing:
            raise ValueError(f"实验 {name} 缺少参数：{', '.join(missing)}")
        result = cls(
            name=name,
            chunk_size=int(payload["chunk_size"]),
            chunk_overlap=int(payload["chunk_overlap"]),
            top_k=int(payload["top_k"]),
            embedding_model=str(payload["embedding_model"]),
            reranker_enable=bool(payload["reranker_enable"]),
            reranker_top_n=int(payload["reranker_top_n"]),
        )
        if result.chunk_size < 300:
            raise ValueError(f"实验 {name} 的 chunk_size 不能小于 300")
        if not 0 <= result.chunk_overlap < result.chunk_size:
            raise ValueError(f"实验 {name} 的 chunk_overlap 必须小于 chunk_size")
        if not 1 <= result.top_k <= 20:
            raise ValueError(f"实验 {name} 的 top_k 必须位于 1 到 20")
        if not 1 <= result.reranker_top_n <= 30:
            raise ValueError(f"实验 {name} 的 reranker_top_n 必须位于 1 到 30")
        return result


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def load_dataset(path: Path) -> list[EvaluationCaseV2]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"无法加载评测集 {path}：{exc}") from exc
    if not isinstance(payload, list):
        raise ValueError("ai_rag_eval_v2.json 顶层必须是数组")

    cases: list[EvaluationCaseV2] = []
    required = {
        "question",
        "category",
        "expected_answer",
        "source_documents",
        "expected_chunks",
        "keywords",
    }
    for index, item in enumerate(payload, 1):
        if not isinstance(item, dict):
            raise ValueError(f"评测集第 {index} 条不是对象")
        missing = sorted(required - item.keys())
        if missing:
            raise ValueError(f"评测集第 {index} 条缺少：{', '.join(missing)}")
        case = EvaluationCaseV2(
            question=str(item["question"]).strip(),
            category=str(item["category"]).strip(),
            expected_answer=str(item["expected_answer"]).strip(),
            source_documents=[str(value).strip() for value in item["source_documents"]],
            expected_chunks=[str(value).strip() for value in item["expected_chunks"]],
            keywords=[str(value).strip() for value in item["keywords"]],
        )
        if not case.question or not case.expected_answer or not case.keywords:
            raise ValueError(f"评测集第 {index} 条存在空的必填内容")
        cases.append(case)

    questions = [case.question for case in cases]
    if len(questions) != len(set(questions)):
        raise ValueError("评测集存在重复 question")
    if len(cases) < 100:
        raise ValueError(f"评测集至少需要 100 条，当前只有 {len(cases)} 条")
    missing_categories = REQUIRED_CATEGORIES - {case.category for case in cases}
    if missing_categories:
        raise ValueError(f"评测集缺少类别：{', '.join(sorted(missing_categories))}")
    return cases


def load_config(path: Path) -> tuple[Path, Path, bool, list[ExperimentConfigV2]]:
    try:
        payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise ValueError(f"无法加载配置 {path}：{exc}") from exc
    if not isinstance(payload, dict):
        raise ValueError("config.yaml 顶层必须是对象")
    dataset_path = (path.parent / str(payload.get("dataset", ""))).resolve()
    output_dir = (path.parent / str(payload.get("output_dir", "results"))).resolve()
    generate_answers = bool(payload.get("generate_answers", True))
    experiments_payload = payload.get("experiments")
    if not isinstance(experiments_payload, dict) or not experiments_payload:
        raise ValueError("config.yaml 至少需要一组 experiments")
    experiments = [
        ExperimentConfigV2.from_dict(name, values)
        for name, values in experiments_payload.items()
    ]
    return dataset_path, output_dir, generate_answers, experiments


def _embedding_text(filename: str, chunk: dict[str, Any]) -> str:
    values = [f"文档：{Path(filename).name}"]
    if chunk.get("heading"):
        values.append(f"章节：{chunk['heading']}")
    if chunk.get("page_start"):
        values.append(f"页码：{chunk['page_start']}")
    values.append(f"正文：{chunk['content']}")
    return "\n".join(values)


def _local_model_path(settings: Settings, model_name: str) -> str:
    """Resolve an already cached Hugging Face model without touching the network."""

    if Path(model_name).exists():
        return model_name
    cache_name = f"models--{model_name.replace('/', '--')}"
    snapshots = settings.embedding_cache_dir / cache_name / "snapshots"
    candidates = sorted(
        (path for path in snapshots.glob("*") if path.is_dir()),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    return str(candidates[0]) if candidates else model_name


def _hit_dict(hit: SearchHit) -> dict[str, Any]:
    return {
        "chunk_id": hit.chunk_id,
        "document_id": hit.document_id,
        "document_name": hit.document_name,
        "chunk_index": hit.chunk_index,
        "heading": hit.heading,
        "page_start": hit.page_start,
        "page_end": hit.page_end,
        "content": hit.content,
    }


class EvaluationRunnerV2:
    """Configuration-driven evaluator using isolated in-memory vector indexes."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.database = Database(settings.sqlite_path)
        self.parser_options = ParserOptions(
            ocr_enabled=settings.ocr_enabled,
            ocr_language=settings.ocr_language,
            ocr_dpi=settings.ocr_dpi,
            table_extraction_enabled=settings.table_extraction_enabled,
        )
        self._parsed_documents: dict[str, dict[str, Any]] = {}
        self._corpus_cache: dict[
            tuple[int, int, str, tuple[str, ...]],
            tuple[
                InMemoryEvaluationDatabase,
                InMemoryEvaluationVectorStore,
                EmbeddingClient,
                int,
            ],
        ] = {}

    def close(self) -> None:
        # Database opens short-lived SQLite connections per operation.
        return None

    def _load_documents(
        self,
        allowed_names: set[str],
    ) -> list[dict[str, Any]]:
        parsed_documents: list[dict[str, Any]] = []
        available_names = {
            document["name"] for document in self.database.list_documents()
        }
        missing_names = allowed_names - available_names
        if missing_names:
            raise ValueError(
                "知识库缺少评测集标注的文档："
                + ", ".join(sorted(missing_names))
            )
        for document in self.database.list_documents():
            if allowed_names and document["name"] not in allowed_names:
                continue
            cached = self._parsed_documents.get(document["name"])
            if cached:
                parsed_documents.append(cached)
                continue
            path = Path(document["file_path"])
            if not path.exists():
                continue
            parsed = parse_document(
                document["name"],
                path.read_bytes(),
                self.parser_options,
            )
            item = {
                "id": document["id"],
                "name": document["name"],
                "sections": parsed.sections,
                "warnings": parsed.warnings,
            }
            self._parsed_documents[document["name"]] = item
            parsed_documents.append(item)
        if not parsed_documents:
            raise ValueError("知识库没有可用于评测的文档")
        return parsed_documents

    def _build_corpus(
        self,
        config: ExperimentConfigV2,
        cases: list[EvaluationCaseV2],
    ) -> tuple[
        InMemoryEvaluationDatabase,
        InMemoryEvaluationVectorStore,
        EmbeddingClient,
        int,
    ]:
        allowed_names = {
            name
            for case in cases
            for name in case.source_documents
        }
        if not allowed_names:
            allowed_names = {
                document["name"]
                for document in self.database.list_documents()
                if document["name"].lower().endswith((".md", ".txt"))
            }
        key = (
            config.chunk_size,
            config.chunk_overlap,
            config.embedding_model,
            tuple(sorted(allowed_names)),
        )
        cached = self._corpus_cache.get(key)
        if cached:
            return cached
        print(
            f"[{config.name}] building isolated corpus for "
            f"{len(allowed_names)} documents...",
            flush=True,
        )

        experiment_settings = replace(
            self.settings,
            chunk_size=config.chunk_size,
            chunk_overlap=config.chunk_overlap,
            embedding_model=_local_model_path(
                self.settings,
                config.embedding_model,
            ),
        )
        embeddings = EmbeddingClient(experiment_settings)
        rows: list[dict[str, Any]] = []
        profile = (
            f"eval-v2:{config.embedding_model}:"
            f"{config.chunk_size}:{config.chunk_overlap}"
        )
        for document in self._load_documents(allowed_names):
            chunks = chunk_sections(
                document["sections"],
                target_size=config.chunk_size,
                overlap=config.chunk_overlap,
            )
            for chunk in chunks:
                identity = (
                    f"{document['id']}:{profile}:{chunk.index}:{chunk.content}"
                )
                rows.append(
                    {
                        "id": hashlib.sha1(identity.encode("utf-8")).hexdigest(),
                        "document_id": document["id"],
                        "document_name": document["name"],
                        "profile": profile,
                        "chunk_index": chunk.index,
                        "heading": chunk.heading,
                        "content": chunk.content,
                        "page_start": chunk.page_start,
                        "page_end": chunk.page_end,
                    }
                )
        vectors = embeddings.embed(
            [_embedding_text(row["document_name"], row) for row in rows]
        )
        corpus = (
            InMemoryEvaluationDatabase(rows, profile),
            InMemoryEvaluationVectorStore(rows, vectors),
            embeddings,
            len(rows),
        )
        self._corpus_cache[key] = corpus
        print(
            f"[{config.name}] corpus ready: {len(rows)} chunks.",
            flush=True,
        )
        return corpus

    def run_experiment(
        self,
        config: ExperimentConfigV2,
        cases: list[EvaluationCaseV2],
        *,
        generate_answers: bool,
    ) -> dict[str, Any]:
        database, vector_store, embeddings, chunk_count = self._build_corpus(
            config,
            cases,
        )
        experiment_settings = replace(
            self.settings,
            chunk_size=config.chunk_size,
            chunk_overlap=config.chunk_overlap,
            retrieval_top_k=config.top_k,
            embedding_model=_local_model_path(
                self.settings,
                config.embedding_model,
            ),
            reranker_enabled=config.reranker_enable,
            reranker_model=_local_model_path(
                self.settings,
                self.settings.reranker_model,
            ),
            reranker_top_n=config.reranker_top_n,
            query_rewrite_enabled=False,
            adaptive_top_k_enabled=False,
        )
        reranker = Reranker(experiment_settings)
        retriever = Retriever(
            database,
            embeddings,
            vector_store,
            reranker,
            database.profile,
        )
        rows: list[dict[str, Any]] = []
        experiment_started = time.perf_counter()

        for index, case in enumerate(cases, 1):
            started = time.perf_counter()
            hits = retriever.search(
                case.question,
                top_k=config.top_k,
                candidate_limit=max(
                    experiment_settings.retrieval_candidate_limit,
                    config.top_k * 5,
                ),
            )
            grounded = bool(
                hits and hits[0].score >= experiment_settings.score_threshold
            )
            if generate_answers and grounded:
                answer, mode = answer_question(
                    experiment_settings,
                    _evaluation_question(case),
                    [],
                    hits,
                    max_tokens=360,
                    max_continuations=1,
                    system_prompt=_evaluation_system_prompt(case),
                )
            elif generate_answers:
                answer = "根据当前知识库无法确定。没有检索到足够相关的文档证据。"
                mode = "refusal"
            else:
                answer = ""
                mode = "retrieval_only"

            hit_rows = [_hit_dict(hit) for hit in hits]
            retrieval_metrics = retrieval_at_k(
                hit_rows,
                case.expected_chunks,
                case.source_documents,
                config.top_k,
            )
            refusal = is_refusal(answer)
            unsupported = bool(not case.answerable and generate_answers and not refusal)
            metrics = {
                **retrieval_metrics,
                "keyword_coverage": (
                    keyword_group_coverage(answer, case.keywords)
                    if generate_answers and case.answerable
                    else None
                ),
                "citation_accuracy": (
                    citation_accuracy(
                        answer,
                        hit_rows,
                        case.expected_chunks,
                        case.source_documents,
                    )
                    if generate_answers and case.answerable
                    else None
                ),
                "answer_completeness": (
                    answer_completeness(answer, case.expected_answer)
                    if generate_answers and case.answerable
                    else None
                ),
                "length_compliant": (
                    len(answer) <= _evaluation_max_chars(case)
                    if generate_answers
                    else None
                ),
                "refusal_correct": (
                    refusal if not case.answerable and generate_answers else None
                ),
                "unsupported_answer": unsupported,
            }
            rows.append(
                {
                    "case_id": f"v2-{index:03d}",
                    "question": case.question,
                    "category": case.category,
                    "expected_answer": case.expected_answer,
                    "source_documents": case.source_documents,
                    "expected_chunks": case.expected_chunks,
                    "retrieved_chunks": hit_rows,
                    "retrieval_scores": [
                        {
                            "chunk_id": hit.chunk_id,
                            "final": hit.score,
                            "dense": hit.semantic_score,
                            "bm25": hit.keyword_score,
                            "reranker": hit.rerank_score,
                        }
                        for hit in hits
                    ],
                    "answer": answer,
                    "citations": extract_citations(answer),
                    "grounded": grounded,
                    "mode": mode,
                    "latency": {
                        "total_ms": round((time.perf_counter() - started) * 1000, 2)
                    },
                    "metrics": metrics,
                }
            )
            if index == 1 or index % 10 == 0 or index == len(cases):
                print(
                    f"[{config.name}] evaluated {index}/{len(cases)} cases.",
                    flush=True,
                )

        return {
            "name": config.name,
            "config": {
                "chunk_size": config.chunk_size,
                "chunk_overlap": config.chunk_overlap,
                "top_k": config.top_k,
                "embedding_model": config.embedding_model,
                "reranker_enable": config.reranker_enable,
                "reranker_top_n": config.reranker_top_n,
            },
            "chunk_count": chunk_count,
            "metrics": self._aggregate(rows, config.top_k),
            "category_metrics": {
                category: self._aggregate(
                    [row for row in rows if row["category"] == category],
                    config.top_k,
                )
                for category in sorted({row["category"] for row in rows})
            },
            "cases": rows,
            "elapsed_ms": round((time.perf_counter() - experiment_started) * 1000, 2),
        }

    @staticmethod
    def _aggregate(rows: list[dict[str, Any]], top_k: int) -> dict[str, Any]:
        def average(name: str) -> float | None:
            values = [
                row["metrics"][name]
                for row in rows
                if row["metrics"].get(name) is not None
            ]
            return round(statistics.fmean(values), 4) if values else None

        latencies = [row["latency"]["total_ms"] for row in rows]
        unanswerable = [
            row for row in rows if row["category"] == "无答案拒答问题"
        ]
        generation_ran = any(
            row.get("mode") in COMPLETED_GENERATION_MODES for row in rows
        )
        unsupported = sum(
            bool(row["metrics"]["unsupported_answer"]) for row in unanswerable
        )
        return {
            f"recall_at_{top_k}": average("recall_at_k"),
            f"precision_at_{top_k}": average("precision_at_k"),
            "mrr": average("mrr"),
            "keyword_coverage": average("keyword_coverage"),
            "citation_accuracy": average("citation_accuracy"),
            "answer_completeness": average("answer_completeness"),
            "length_compliance_rate": average("length_compliant"),
            "unsupported_answer_rate": (
                round(unsupported / len(unanswerable), 4)
                if unanswerable and generation_ran
                else None
            ),
            "average_latency_ms": round(statistics.fmean(latencies), 2),
            "p95_latency_ms": round(percentile(latencies, 95), 2),
        }


def _metric(value: Any) -> str:
    if value is None:
        return "-"
    if isinstance(value, float):
        return f"{value:.4f}"
    return str(value)


def write_report(result: dict[str, Any], path: Path) -> None:
    lines = [
        "# AI Expert RAG Evaluation v2 实验报告",
        "",
        f"- 运行 ID：`{result['run_id']}`",
        f"- 数据集：`{result['dataset']}`",
        f"- 测试集规模：{result['question_count']} 条",
        f"- 生成答案：{'是' if result['generate_answers'] else '否（检索冒烟模式）'}",
        *(
            [
                f"- 生成状态：{'完整' if result.get('generation_complete') else '未完整'}",
                f"- 生成进度：{result.get('generation_progress', {}).get('completed', 0)}"
                f"/{result.get('generation_progress', {}).get('total', 0)}，"
                f"失败 {result.get('generation_progress', {}).get('failed', 0)}",
            ]
            if "generation_complete" in result
            else []
        ),
        f"- 开始时间：{result['started_at']}",
        f"- 完成时间：{result['finished_at']}",
        "",
        "## 类别分布",
        "",
        "| 类别 | 数量 |",
        "|---|---:|",
    ]
    for category, count in result["category_distribution"].items():
        lines.append(f"| {category} | {count} |")

    lines.extend(
        [
            "",
            "## 实验配置",
            "",
            "| 实验 | chunk size | overlap | top-k | embedding | reranker | reranker top-n |",
            "|---|---:|---:|---:|---|:---:|---:|",
        ]
    )
    for experiment in result["experiments"]:
        config = experiment["config"]
        lines.append(
            f"| {experiment['name']} | {config['chunk_size']} | "
            f"{config['chunk_overlap']} | {config['top_k']} | "
            f"{config['embedding_model']} | "
            f"{'开' if config['reranker_enable'] else '关'} | "
            f"{config['reranker_top_n']} |"
        )

    lines.extend(
        [
            "",
            "## 指标结果",
            "",
            "| 实验 | Recall@K | Precision@K | MRR | 关键词覆盖 | 引用准确率 | 答案完整度 | 长度合规率 | Unsupported Answer Rate | 平均延迟(ms) | P95(ms) |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for experiment in result["experiments"]:
        metrics = experiment["metrics"]
        recall_key = next(key for key in metrics if key.startswith("recall_at_"))
        precision_key = next(key for key in metrics if key.startswith("precision_at_"))
        lines.append(
            f"| {experiment['name']} | {_metric(metrics[recall_key])} | "
            f"{_metric(metrics[precision_key])} | {_metric(metrics['mrr'])} | "
            f"{_metric(metrics['keyword_coverage'])} | "
            f"{_metric(metrics['citation_accuracy'])} | "
            f"{_metric(metrics['answer_completeness'])} | "
            f"{_metric(metrics['length_compliance_rate'])} | "
            f"{_metric(metrics['unsupported_answer_rate'])} | "
            f"{_metric(metrics['average_latency_ms'])} | "
            f"{_metric(metrics['p95_latency_ms'])} |"
        )

    lines.extend(
        [
            "",
            "## 分类别指标",
            "",
            "| 实验 | 类别 | Recall@K | Precision@K | MRR | 关键词覆盖 | 引用准确率 | 答案完整度 | 长度合规率 | Unsupported Answer Rate |",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for experiment in result["experiments"]:
        for category, metrics in experiment.get("category_metrics", {}).items():
            recall_key = next(
                key for key in metrics if key.startswith("recall_at_")
            )
            precision_key = next(
                key for key in metrics if key.startswith("precision_at_")
            )
            lines.append(
                f"| {experiment['name']} | {category} | "
                f"{_metric(metrics[recall_key])} | "
                f"{_metric(metrics[precision_key])} | "
                f"{_metric(metrics['mrr'])} | "
                f"{_metric(metrics['keyword_coverage'])} | "
                f"{_metric(metrics['citation_accuracy'])} | "
                f"{_metric(metrics['answer_completeness'])} | "
                f"{_metric(metrics['length_compliance_rate'])} | "
                f"{_metric(metrics['unsupported_answer_rate'])} |"
            )

    if len(result["experiments"]) >= 2:
        baseline, optimized = result["experiments"][:2]
        baseline_recall_key = next(
            key for key in baseline["metrics"] if key.startswith("recall_at_")
        )
        optimized_recall_key = next(
            key for key in optimized["metrics"] if key.startswith("recall_at_")
        )
        baseline_recall = baseline["metrics"][baseline_recall_key]
        optimized_recall = optimized["metrics"][optimized_recall_key]
        baseline_mrr = baseline["metrics"]["mrr"]
        optimized_mrr = optimized["metrics"]["mrr"]
        latency_ratio = (
            optimized["metrics"]["average_latency_ms"]
            / max(1.0, baseline["metrics"]["average_latency_ms"])
        )
        lines.extend(
            [
                "",
                "## Baseline 与 Optimized 差异",
                "",
                f"- Recall：{_metric(baseline_recall)} → "
                f"{_metric(optimized_recall)}，变化 "
                f"{(optimized_recall - baseline_recall) * 100:+.2f} 个百分点。",
                f"- MRR：{_metric(baseline_mrr)} → "
                f"{_metric(optimized_mrr)}，变化 "
                f"{(optimized_mrr - baseline_mrr) * 100:+.2f} 个百分点。",
                f"- 平均延迟：{baseline['metrics']['average_latency_ms']:.2f} ms → "
                f"{optimized['metrics']['average_latency_ms']:.2f} ms，"
                f"约为 {latency_ratio:.2f} 倍。",
                "- 两组配置同时改变了切块、top-k和重排开关，因此该差异表示端到端配置收益，不能单独归因于某一个参数。",
            ]
        )
        common = result.get("common_k_comparison")
        if common:
            common_k = common["k"]
            common_values = common["experiments"]
            baseline_common = common_values.get(baseline["name"], {})
            optimized_common = common_values.get(optimized["name"], {})
            recall_key = f"recall_at_{common_k}"
            precision_key = f"precision_at_{common_k}"
            lines.extend(
                [
                    "",
                    f"### 相同 Top-{common_k} 公平口径",
                    "",
                    f"- Recall@{common_k}："
                    f"{_metric(baseline_common.get(recall_key))} → "
                    f"{_metric(optimized_common.get(recall_key))}，变化 "
                    f"{(optimized_common[recall_key] - baseline_common[recall_key]) * 100:+.2f} 个百分点。",
                    f"- Precision@{common_k}："
                    f"{_metric(baseline_common.get(precision_key))} → "
                    f"{_metric(optimized_common.get(precision_key))}，变化 "
                    f"{(optimized_common[precision_key] - baseline_common[precision_key]) * 100:+.2f} 个百分点。",
                    f"- MRR：{_metric(baseline_common.get('mrr'))} → "
                    f"{_metric(optimized_common.get('mrr'))}，变化 "
                    f"{(optimized_common['mrr'] - baseline_common['mrr']) * 100:+.2f} 个百分点。",
                ]
            )

    lines.extend(["", "## 错误案例分析", ""])
    for experiment in result["experiments"]:
        ranked = sorted(
            experiment["cases"],
            key=lambda row: (
                row["metrics"]["recall_at_k"]
                if row["metrics"]["recall_at_k"] is not None
                else 1.0,
                row["metrics"]["keyword_coverage"]
                if row["metrics"]["keyword_coverage"] is not None
                else 1.0,
            ),
        )[:5]
        lines.append(f"### {experiment['name']}")
        lines.append("")
        for row in ranked:
            metrics = row["metrics"]
            lines.append(
                f"- `{row['case_id']}` {row['question']}；"
                f"Recall={_metric(metrics['recall_at_k'])}，"
                f"关键词覆盖={_metric(metrics['keyword_coverage'])}，"
                f"引用准确率={_metric(metrics['citation_accuracy'])}。"
            )
        lines.append("")

    lines.extend(
        [
            "## 优化建议",
            "",
            "1. 优先检查 Recall@K 为 0 的样本，确认问题在解析、切块、召回还是标注阶段失败。",
            "2. 若 Recall 提升而 Precision 明显下降，减少 top-k 或缩短传给生成模型的低相关证据。",
            "3. 单独比较开启重排前后的 MRR、引用准确率和延迟，只有质量收益覆盖延迟成本时才默认启用。",
            "4. 对无答案问题持续降低 Unsupported Answer Rate，不能用提高回答率掩盖知识库缺失。",
            "5. 将线上失败问题追加到新版本数据集，不直接修改已发布的 v2 基准。",
            "",
            "## 指标口径",
            "",
            "- Recall@K：前 K 条结果覆盖了多少标准证据锚点。",
            "- Precision@K：前 K 条结果中命中标准证据锚点的比例。",
            "- MRR：第一条相关证据排名的倒数。",
            "- 关键词覆盖：答案覆盖必需概念组的比例，`a|b` 表示可接受同义表达。",
            "- 引用准确率：答案使用的唯一引用编号中，指向标注证据的比例；重复引用不重复计权。",
            "- 答案完整度：标准答案词汇单元在模型答案中的召回比例，是可复现的词法代理指标。",
            "- Unsupported Answer Rate：无答案题中系统未拒答而继续作答的比例，越低越好。",
        ]
    )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _persist_result(
    result: dict[str, Any],
    output_dir: Path,
) -> dict[str, Any]:
    result["common_k_comparison"] = _common_k_comparison(result)
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / f"{result['run_id']}.json"
    run_report_path = output_dir / f"{result['run_id']}.md"
    report_path = EVALUATION_ROOT / "report.md"
    result["artifacts"] = {
        "json": str(json_path),
        "markdown": str(report_path),
        "run_markdown": str(run_report_path),
    }
    json_path.write_text(
        json.dumps(result, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    write_report(result, report_path)
    write_report(result, run_report_path)
    return result


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    temporary.replace(path)


def _generation_progress(
    result: dict[str, Any],
    experiment_names: set[str] | None,
) -> dict[str, Any]:
    selected = [
        experiment
        for experiment in result.get("experiments", [])
        if not experiment_names or experiment["name"] in experiment_names
    ]
    rows = [row for experiment in selected for row in experiment.get("cases", [])]
    completed = sum(row.get("mode") in COMPLETED_GENERATION_MODES for row in rows)
    failed = sum(row.get("mode") == "generation_error" for row in rows)
    return {
        "total": len(rows),
        "completed": completed,
        "failed": failed,
        "pending": max(0, len(rows) - completed - failed),
        "experiments": {
            experiment["name"]: {
                "total": len(experiment.get("cases", [])),
                "completed": sum(
                    row.get("mode") in COMPLETED_GENERATION_MODES
                    for row in experiment.get("cases", [])
                ),
                "failed": sum(
                    row.get("mode") == "generation_error"
                    for row in experiment.get("cases", [])
                ),
            }
            for experiment in selected
        },
        "updated_at": _utc_now(),
    }


def _write_generation_checkpoint(
    result: dict[str, Any],
    checkpoint_path: Path,
    experiment_names: set[str] | None,
) -> None:
    result["generation_progress"] = _generation_progress(
        result,
        experiment_names,
    )
    _atomic_write_json(checkpoint_path, result)


def _common_k_comparison(result: dict[str, Any]) -> dict[str, Any] | None:
    experiments = result.get("experiments") or []
    if not experiments:
        return None
    common_k = min(int(item["config"]["top_k"]) for item in experiments)
    values: dict[str, dict[str, float | None]] = {}
    for experiment in experiments:
        metrics = [
            retrieval_at_k(
                row["retrieved_chunks"],
                row.get("expected_chunks") or [],
                row.get("source_documents") or [],
                common_k,
            )
            for row in experiment["cases"]
        ]

        def average(name: str) -> float | None:
            selected = [
                metric[name]
                for metric in metrics
                if metric[name] is not None
            ]
            return round(statistics.fmean(selected), 4) if selected else None

        values[experiment["name"]] = {
            f"recall_at_{common_k}": average("recall_at_k"),
            f"precision_at_{common_k}": average("precision_at_k"),
            "mrr": average("mrr"),
        }
    return {"k": common_k, "experiments": values}


def _rescore_rows(
    result: dict[str, Any],
    cases: list[EvaluationCaseV2],
) -> dict[str, Any]:
    by_question = {case.question: case for case in cases}
    for experiment in result["experiments"]:
        top_k = int(experiment["config"]["top_k"])
        for row in experiment["cases"]:
            case = by_question.get(row["question"])
            if not case:
                raise ValueError(f"新数据集中找不到问题：{row['question']}")
            row["expected_answer"] = case.expected_answer
            row["source_documents"] = case.source_documents
            row["expected_chunks"] = case.expected_chunks
            retrieved = row["retrieved_chunks"]
            answer = row.get("answer") or ""
            generated = row.get("mode") in COMPLETED_GENERATION_MODES
            refusal = is_refusal(answer)
            row["metrics"] = {
                **retrieval_at_k(
                    retrieved,
                    case.expected_chunks,
                    case.source_documents,
                    top_k,
                ),
                "keyword_coverage": (
                    keyword_group_coverage(answer, case.keywords)
                    if generated and case.answerable
                    else None
                ),
                "citation_accuracy": (
                    citation_accuracy(
                        answer,
                        retrieved,
                        case.expected_chunks,
                        case.source_documents,
                    )
                    if generated and case.answerable
                    else None
                ),
                "answer_completeness": (
                    answer_completeness(answer, case.expected_answer)
                    if generated and case.answerable
                    else None
                ),
                "length_compliant": (
                    len(answer) <= _evaluation_max_chars(case)
                    if generated
                    else None
                ),
                "refusal_correct": (
                    refusal if generated and not case.answerable else None
                ),
                "unsupported_answer": bool(
                    generated and not case.answerable and not refusal
                ),
            }
        experiment["metrics"] = EvaluationRunnerV2._aggregate(
            experiment["cases"],
            top_k,
        )
        experiment["category_metrics"] = {
            category: EvaluationRunnerV2._aggregate(
                [
                    row
                    for row in experiment["cases"]
                    if row["category"] == category
                ],
                top_k,
            )
            for category in sorted(
                {row["category"] for row in experiment["cases"]}
            )
        }
    return result


def rescore_saved_result(
    result_path: Path,
    config_path: Path,
) -> dict[str, Any]:
    dataset_path, output_dir, _generate_answers, _experiments = load_config(
        config_path
    )
    cases = load_dataset(dataset_path)
    result = json.loads(result_path.read_text(encoding="utf-8"))
    parent_run_id = result["run_id"]
    result = _rescore_rows(result, cases)
    result["run_id"] = str(uuid.uuid4())
    result["parent_run_id"] = parent_run_id
    result["dataset"] = str(dataset_path)
    result["finished_at"] = _utc_now()
    result["rescored_at"] = result["finished_at"]
    result.pop("artifacts", None)
    return _persist_result(result, output_dir)


def _selected_questions(
    cases: list[EvaluationCaseV2],
    sample_per_category: int | None,
    limit: int | None = None,
) -> set[str]:
    if not sample_per_category:
        selected_cases = cases[:limit] if limit else cases
        return {case.question for case in selected_cases}
    counts: dict[str, int] = {}
    selected: list[str] = []
    for case in cases:
        current = counts.get(case.category, 0)
        if current >= sample_per_category:
            continue
        selected.append(case.question)
        counts[case.category] = current + 1
    return set(selected[:limit] if limit else selected)


def _restore_hits(row: dict[str, Any]) -> list[SearchHit]:
    scores = {
        item["chunk_id"]: item
        for item in row.get("retrieval_scores", [])
    }
    hits: list[SearchHit] = []
    for item in row["retrieved_chunks"]:
        score = scores.get(item["chunk_id"], {})
        hits.append(
            SearchHit(
                chunk_id=item["chunk_id"],
                document_id=item["document_id"],
                document_name=item["document_name"],
                chunk_index=item["chunk_index"],
                heading=item.get("heading"),
                page_start=item.get("page_start"),
                page_end=item.get("page_end"),
                content=item["content"],
                score=float(score.get("final", 0.0)),
                semantic_score=float(score.get("dense", 0.0)),
                keyword_score=float(score.get("bm25", 0.0)),
                rerank_score=(
                    float(score["reranker"])
                    if score.get("reranker") is not None
                    else None
                ),
            )
        )
    return hits


def generate_from_saved_result(
    result_path: Path,
    config_path: Path,
    *,
    sample_per_category: int | None = None,
    experiment_names: set[str] | None = None,
    limit: int | None = None,
    checkpoint_path: Path | None = None,
    resume: bool = False,
    checkpoint_every: int = 1,
    max_retries: int = 1,
) -> dict[str, Any]:
    dataset_path, output_dir, _generate_answers, experiments = load_config(
        config_path
    )
    cases = load_dataset(dataset_path)
    case_by_question = {case.question: case for case in cases}
    selected = _selected_questions(cases, sample_per_category, limit)
    generation_options = {
        "sample_per_category": sample_per_category,
        "experiments": sorted(experiment_names or []),
        "policy_version": GENERATION_POLICY_VERSION,
        "limit": limit,
    }
    if resume:
        if not checkpoint_path or not checkpoint_path.exists():
            raise ValueError("--resume 需要已存在的 --checkpoint 文件")
        result = json.loads(checkpoint_path.read_text(encoding="utf-8"))
        if result.get("generation_options") != generation_options:
            raise ValueError("检查点的抽样或实验选项与本次命令不一致")
        parent_run_id = result["parent_run_id"]
    else:
        result = json.loads(result_path.read_text(encoding="utf-8"))
        parent_run_id = result["run_id"]
        result["run_id"] = str(uuid.uuid4())
        result["parent_run_id"] = parent_run_id
        result["generation_started_at"] = _utc_now()
        result["generation_options"] = generation_options
    experiment_config = {item.name: item for item in experiments}
    unknown_experiments = set(experiment_names or []) - set(experiment_config)
    if unknown_experiments:
        raise ValueError(
            "config.yaml 中不存在实验："
            + ", ".join(sorted(unknown_experiments))
        )
    base_settings = get_settings()
    checkpoint_every = max(1, checkpoint_every)
    max_retries = max(0, max_retries)
    processed_since_checkpoint = 0

    for experiment in result["experiments"]:
        saved_config = experiment_config.get(experiment["name"])
        if not saved_config:
            raise ValueError(f"config.yaml 缺少实验：{experiment['name']}")
        generation_settings = replace(
            base_settings,
            chunk_size=saved_config.chunk_size,
            chunk_overlap=saved_config.chunk_overlap,
            retrieval_top_k=saved_config.top_k,
            embedding_model=saved_config.embedding_model,
            reranker_enabled=saved_config.reranker_enable,
            reranker_top_n=saved_config.reranker_top_n,
            query_rewrite_enabled=False,
            adaptive_top_k_enabled=False,
        )
        experiment["config"] = {
            "chunk_size": saved_config.chunk_size,
            "chunk_overlap": saved_config.chunk_overlap,
            "top_k": saved_config.top_k,
            "embedding_model": saved_config.embedding_model,
            "reranker_enable": saved_config.reranker_enable,
            "reranker_top_n": saved_config.reranker_top_n,
        }
        experiment["cases"] = [
            row for row in experiment["cases"] if row["question"] in selected
        ]
        for row in experiment["cases"]:
            allowed_ids = {
                item["chunk_id"]
                for item in row["retrieved_chunks"][: saved_config.top_k]
            }
            row["retrieved_chunks"] = row["retrieved_chunks"][: saved_config.top_k]
            row["retrieval_scores"] = [
                item
                for item in row.get("retrieval_scores", [])
                if item["chunk_id"] in allowed_ids
            ]
        if experiment_names and experiment["name"] not in experiment_names:
            continue
        for index, row in enumerate(experiment["cases"], 1):
            if row.get("mode") in COMPLETED_GENERATION_MODES:
                continue
            case = case_by_question[row["question"]]
            hits = _restore_hits(row)
            generation_started = time.perf_counter()
            grounded = bool(
                hits and hits[0].score >= generation_settings.score_threshold
            )
            generation_error = None
            if grounded:
                for attempt in range(max_retries + 1):
                    try:
                        answer, mode = answer_question(
                            generation_settings,
                            _evaluation_question(case),
                            [],
                            hits,
                            max_tokens=360,
                            max_continuations=1,
                            system_prompt=_evaluation_system_prompt(case),
                        )
                        break
                    except RuntimeError as exc:
                        generation_error = str(exc)
                        if attempt >= max_retries:
                            answer, mode = "", "generation_error"
            else:
                answer = "根据当前知识库无法确定。没有检索到足够相关的文档证据。"
                mode = "refusal"
            generation_ms = round(
                (time.perf_counter() - generation_started) * 1000,
                2,
            )
            saved_latency = row.get("latency", {})
            retrieval_ms = float(
                saved_latency.get(
                    "retrieval_ms",
                    saved_latency.get("total_ms", 0.0),
                )
            )
            row["answer"] = answer
            row["citations"] = extract_citations(answer)
            row["grounded"] = grounded
            row["mode"] = mode
            if generation_error and mode == "generation_error":
                row["generation_error"] = generation_error
            else:
                row.pop("generation_error", None)
            row["latency"] = {
                "retrieval_ms": retrieval_ms,
                "generation_ms": generation_ms,
                "total_ms": round(retrieval_ms + generation_ms, 2),
            }
            processed_since_checkpoint += 1
            if checkpoint_path and processed_since_checkpoint >= checkpoint_every:
                _write_generation_checkpoint(
                    result,
                    checkpoint_path,
                    experiment_names,
                )
                processed_since_checkpoint = 0
            progress = _generation_progress(result, experiment_names)
            if (
                progress["completed"] == 1
                or progress["completed"] % 10 == 0
                or progress["completed"] + progress["failed"] == progress["total"]
            ):
                print(
                    f"[{experiment['name']}] generated "
                    f"{progress['completed']}/{progress['total']} answers "
                    f"({progress['failed']} failed).",
                    flush=True,
                )

    result["dataset"] = str(dataset_path)
    result["question_count"] = len(selected)
    result["category_distribution"] = {
        category: sum(
            case.category == category and case.question in selected
            for case in cases
        )
        for category in sorted({case.category for case in cases})
    }
    result["generate_answers"] = True
    result["finished_at"] = _utc_now()
    result["generated_from_saved_retrieval"] = True
    progress = _generation_progress(result, experiment_names)
    result["generation_progress"] = progress
    result["generation_complete"] = (
        progress["completed"] == progress["total"] and progress["failed"] == 0
    )
    result.pop("artifacts", None)
    result = _rescore_rows(result, cases)
    persisted = _persist_result(result, output_dir)
    if checkpoint_path:
        _write_generation_checkpoint(
            persisted,
            checkpoint_path,
            experiment_names,
        )
    return persisted


def run(
    config_path: Path,
    *,
    limit: int | None = None,
    retrieval_only: bool = False,
) -> dict[str, Any]:
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
    dataset_path, output_dir, generate_answers, experiments = load_config(config_path)
    cases = load_dataset(dataset_path)
    if limit:
        cases = cases[:limit]
    if retrieval_only:
        generate_answers = False

    started_at = _utc_now()
    runner = EvaluationRunnerV2(get_settings())
    try:
        experiment_results = [
            runner.run_experiment(
                experiment,
                cases,
                generate_answers=generate_answers,
            )
            for experiment in experiments
        ]
    finally:
        runner.close()

    result = {
        "run_id": str(uuid.uuid4()),
        "dataset": str(dataset_path),
        "question_count": len(cases),
        "category_distribution": {
            category: sum(case.category == category for case in cases)
            for category in sorted({case.category for case in cases})
        },
        "generate_answers": generate_answers,
        "started_at": started_at,
        "finished_at": _utc_now(),
        "experiments": experiment_results,
    }
    return _persist_result(result, output_dir)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run AI Expert RAG Evaluation v2")
    parser.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CONFIG,
        help="Path to config.yaml",
    )
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument(
        "--retrieval-only",
        action="store_true",
        help="Skip local LLM generation for a fast retrieval smoke test",
    )
    parser.add_argument(
        "--rescore",
        type=Path,
        default=None,
        help="Recalculate metrics for a saved result without model inference",
    )
    parser.add_argument(
        "--generate-from",
        type=Path,
        default=None,
        help="Generate answers from a saved retrieval result",
    )
    parser.add_argument(
        "--sample-per-category",
        type=int,
        default=None,
        help="When using --generate-from, evaluate N cases per category",
    )
    parser.add_argument(
        "--experiment",
        action="append",
        default=None,
        help="With --generate-from, regenerate only the named experiment",
    )
    parser.add_argument(
        "--checkpoint",
        type=Path,
        default=None,
        help="Save generation progress after each batch for interruption recovery",
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Resume --generate-from from an existing checkpoint",
    )
    parser.add_argument(
        "--checkpoint-every",
        type=int,
        default=1,
        help="Persist progress after this many newly processed cases",
    )
    parser.add_argument(
        "--max-retries",
        type=int,
        default=1,
        help="Retries for each failed local LLM request",
    )
    args = parser.parse_args(argv)
    try:
        if args.rescore and args.generate_from:
            raise ValueError("--rescore 与 --generate-from 不能同时使用")
        if args.rescore:
            result = rescore_saved_result(
                args.rescore.resolve(),
                args.config.resolve(),
            )
        elif args.generate_from:
            result = generate_from_saved_result(
                args.generate_from.resolve(),
                args.config.resolve(),
                sample_per_category=args.sample_per_category,
                experiment_names=set(args.experiment or []),
                limit=args.limit,
                checkpoint_path=(
                    args.checkpoint.resolve() if args.checkpoint else None
                ),
                resume=args.resume,
                checkpoint_every=args.checkpoint_every,
                max_retries=args.max_retries,
            )
        else:
            result = run(
                args.config.resolve(),
                limit=args.limit,
                retrieval_only=args.retrieval_only,
            )
    except Exception as exc:
        print(f"Evaluation failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result["artifacts"], ensure_ascii=False, indent=2))
    if result.get("generation_complete") is False:
        print(
            "Generation finished with incomplete cases; resume from the checkpoint.",
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
