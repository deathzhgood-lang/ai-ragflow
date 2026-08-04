from pathlib import Path

import pytest

from backend.evaluation.metrics import (
    answer_completeness,
    citation_accuracy,
    is_refusal,
    keyword_group_coverage,
    retrieval_at_k,
)
from backend.evaluation.run_eval import (
    REQUIRED_CATEGORIES,
    _atomic_write_json,
    _generation_progress,
    _evaluation_system_prompt,
    _evaluation_question,
    _evaluation_max_chars,
    _selected_questions,
    load_config,
    load_dataset,
)


EVALUATION_DIR = Path(__file__).resolve().parents[1] / "evaluation"


def test_v2_dataset_has_at_least_100_unique_balanced_cases():
    cases = load_dataset(EVALUATION_DIR / "datasets" / "ai_rag_eval_v2.json")

    assert len(cases) >= 100
    assert len({case.question for case in cases}) == len(cases)
    assert REQUIRED_CATEGORIES <= {case.category for case in cases}
    assert all(case.keywords for case in cases)


def test_v2_config_defines_baseline_and_optimized_matrix():
    dataset_path, output_dir, generate_answers, experiments = load_config(
        EVALUATION_DIR / "config.yaml"
    )

    assert dataset_path.name == "ai_rag_eval_v2.json"
    assert output_dir.name == "results"
    assert generate_answers is True
    assert [experiment.name for experiment in experiments] == [
        "baseline",
        "optimized",
    ]


def test_retrieval_metrics_use_stable_chunk_anchors():
    hits = [
        {
            "document_name": "05_RAG检索增强生成与知识工程.md",
            "heading": "6. 查询改写、融合与重排",
            "content": "RRF依据排名融合，Reranker进一步重排候选。",
        },
        {
            "document_name": "03_基础模型与大语言模型.md",
            "heading": "2. Token与Tokenizer",
            "content": "Token不是字符。",
        },
    ]

    metrics = retrieval_at_k(
        hits,
        ["查询改写、融合与重排|RRF融合"],
        ["05_RAG检索增强生成与知识工程.md"],
        2,
    )

    assert metrics == {
        "recall_at_k": 1.0,
        "precision_at_k": 0.5,
        "mrr": 1.0,
    }
    assert citation_accuracy(
        "RRF适合融合异构排序。[1]",
        hits,
        ["查询改写、融合与重排|RRF融合"],
        ["05_RAG检索增强生成与知识工程.md"],
    ) == 1.0


def test_generation_and_refusal_metrics_are_deterministic():
    assert keyword_group_coverage(
        "证据不足，因此根据当前知识库无法确定。",
        ["证据不足|没有证据", "无法确定"],
    ) == 1.0
    assert is_refusal("根据当前知识库无法确定。")
    assert answer_completeness("RAG包含索引、检索和生成。", "索引、检索和生成") == pytest.approx(1.0)


def test_generation_checkpoint_progress_and_atomic_write(tmp_path):
    result = {
        "experiments": [
            {
                "name": "baseline",
                "cases": [
                    {"mode": "api"},
                    {"mode": "generation_error"},
                    {"mode": "retrieval_only"},
                ],
            },
            {
                "name": "optimized",
                "cases": [
                    {"mode": "refusal"},
                    {"mode": "extractive-demo"},
                ],
            },
        ]
    }

    progress = _generation_progress(result, {"optimized"})
    assert progress["total"] == 2
    assert progress["completed"] == 2
    assert progress["failed"] == 0
    assert progress["pending"] == 0

    checkpoint = tmp_path / "progress.json"
    _atomic_write_json(checkpoint, {"progress": progress})
    assert checkpoint.exists()
    assert not checkpoint.with_suffix(".json.tmp").exists()


def test_evaluation_generation_prompt_enforces_concise_complete_answers():
    cases = load_dataset(EVALUATION_DIR / "datasets" / "ai_rag_eval_v2.json")
    factual = next(case for case in cases if case.category == "基础事实查询")
    summary = next(case for case in cases if case.category == "长文档总结")
    unsupported = next(case for case in cases if case.category == "无答案拒答问题")

    assert "80 至 160 个汉字" in _evaluation_system_prompt(factual)
    assert "180 至 260 个汉字" in _evaluation_system_prompt(summary)
    assert "根据当前知识库无法确定" in _evaluation_system_prompt(unsupported)
    assert "禁止输出半句话" in _evaluation_system_prompt(factual)
    assert "不要为了使用全部证据" in _evaluation_question(factual)
    assert _evaluation_max_chars(factual) == 160
    assert _evaluation_max_chars(summary) == 260
    assert _evaluation_max_chars(unsupported) == 100
    assert len(_selected_questions(cases, None, 1)) == 1
    assert len(_selected_questions(cases, 1, 3)) == 3
