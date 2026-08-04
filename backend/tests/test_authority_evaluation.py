from pathlib import Path

from backend.evaluation.run_authority_eval import aggregate, evaluate_case, load_dataset


EVALUATION_ROOT = Path(__file__).resolve().parents[1] / "evaluation"


def test_authority_dataset_covers_four_official_knowledge_domains():
    cases = load_dataset(EVALUATION_ROOT / "datasets" / "ai_authority_eval_v1.json")

    assert len(cases) == 24
    assert len({case["case_id"] for case in cases}) == 24
    assert {case["domain"] for case in cases} == {
        "中国人工智能治理",
        "AI风险管理",
        "AI安全测试",
        "AI工程技术栈",
    }
    assert all(case["source_documents"] for case in cases)
    assert all(case["expected_chunks"] for case in cases)


def test_authority_metrics_measure_source_and_anchor_recall():
    case = {
        "case_id": "authority-test",
        "domain": "AI风险管理",
        "question": "测试问题",
        "category": "基础事实查询",
        "expected_answer": "测试答案",
        "source_documents": ["official-a.md", "official-b.md"],
        "expected_chunks": ["Govern Map Measure Manage", "voluntary"],
        "keywords": ["Govern"],
    }
    response = {
        "elapsed_ms": 120,
        "plan": {"top_k": 3},
        "results": [
            {
                "chunk_id": "a-1",
                "document_name": "official-a.md",
                "heading": "Core",
                "content": "Govern Map Measure Manage",
                "score": 0.9,
                "semantic_score": 0.8,
                "keyword_score": 0.7,
                "rerank_score": 0.95,
            },
            {
                "chunk_id": "x-1",
                "document_name": "unrelated.md",
                "heading": None,
                "content": "unrelated",
                "score": 0.4,
                "semantic_score": 0.4,
                "keyword_score": 0.0,
                "rerank_score": 0.2,
            },
        ],
    }

    row = evaluate_case(case, response, top_k=3)
    metrics = aggregate([row], top_k=3)

    assert row["metrics"]["source_recall_at_k"] == 0.5
    assert row["metrics"]["source_precision_at_k"] == 0.5
    assert row["metrics"]["mrr"] == 1.0
    assert row["metrics"]["anchor_recall_at_k"] == 0.5
    assert metrics["source_recall_at_3"] == 0.5
