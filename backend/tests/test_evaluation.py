from backend.evaluation.evaluation_pipeline import load_evaluation_set


def test_ai_evaluation_set_is_versioned_unique_and_covers_core_domains():
    questions = load_evaluation_set()
    assert len(questions) >= 20
    assert len({item.id for item in questions}) == len(questions)
    categories = {item.category for item in questions}
    assert {"机器学习基础", "Transformer", "大语言模型", "RAG", "智能体", "AI安全"} <= categories
    assert all(item.expected_keywords for item in questions)
