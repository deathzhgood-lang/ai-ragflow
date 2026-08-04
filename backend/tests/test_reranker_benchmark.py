from backend.evaluation.benchmark_reranker import _retrieval_quality
from backend.evaluation.run_eval import EvaluationCaseV2


def test_saved_result_truncation_quality_uses_requested_k():
    case = EvaluationCaseV2(
        question="测试问题",
        category="基础事实查询",
        expected_answer="标准答案",
        source_documents=["a.md"],
        expected_chunks=["目标章节"],
        keywords=["标准"],
    )
    rows = [
        {
            "question": case.question,
            "retrieved_chunks": [
                {
                    "document_name": "noise.md",
                    "heading": "噪声",
                    "content": "无关",
                },
                {
                    "document_name": "a.md",
                    "heading": "目标章节",
                    "content": "标准答案",
                },
            ],
        }
    ]

    at_one = _retrieval_quality(rows, {case.question: case}, 1)
    at_two = _retrieval_quality(rows, {case.question: case}, 2)

    assert at_one["recall_at_k"] == 0.0
    assert at_two["recall_at_k"] == 1.0
    assert at_two["mrr"] == 0.5
