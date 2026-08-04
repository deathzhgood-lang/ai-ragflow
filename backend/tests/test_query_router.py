from backend.agent.intent_classifier import (
    extract_query_entities,
    is_fine_tuning_question,
    is_procedure_question,
    plan_query,
)
from backend.core.config import get_settings


def _settings(tmp_path, monkeypatch):
    monkeypatch.setenv("RAG_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MODEL_CACHE_DIR", str(tmp_path / "models"))
    monkeypatch.setenv("EMBEDDING_BACKEND", "hash")
    monkeypatch.setenv("RERANKER_ENABLED", "false")
    return get_settings()


def test_query_router_uses_larger_top_k_for_comparison(tmp_path, monkeypatch):
    settings = _settings(tmp_path, monkeypatch)
    exact = plan_query(settings, "RRF 是什么？")
    comparison = plan_query(settings, "RAG 和微调有什么本质区别，分别有哪些优缺点？")
    assert exact.route == "exact"
    assert exact.top_k == 3
    assert comparison.route == "comparison"
    assert comparison.top_k == 6
    assert comparison.candidate_limit >= comparison.top_k * 5


def test_explicit_top_k_overrides_adaptive_value(tmp_path, monkeypatch):
    settings = _settings(tmp_path, monkeypatch)
    plan = plan_query(settings, "全面介绍人工智能技术栈", requested_top_k=3)
    assert plan.route == "broad"
    assert plan.top_k == 3


def test_multiple_named_technologies_route_to_multi_hop(tmp_path, monkeypatch):
    settings = _settings(tmp_path, monkeypatch)
    plan = plan_query(
        settings,
        "在企业级AI应用中，FastAPI、Qdrant、PyTorch 和 MLflow 分别承担什么职责？",
    )

    assert plan.route == "multi_hop"
    assert plan.top_k == 6
    assert plan.use_query_rewrite is True
    assert "多个并列实体" in plan.reason
    assert extract_query_entities(
        "FastAPI、Qdrant、PyTorch 和 MLflow 分别承担什么职责？"
    ) == ["FastAPI", "Qdrant", "PyTorch", "MLflow"]


def test_how_to_question_routes_to_procedural_multi_hop(tmp_path, monkeypatch):
    settings = _settings(tmp_path, monkeypatch)

    first = plan_query(settings, "如何实现微调")
    follow_up = plan_query(settings, "我现在想对一个模型进行微调，我该怎么做")

    assert first.route == "multi_hop"
    assert follow_up.route == "multi_hop"
    assert first.top_k == 6
    assert "准备、执行、评测和部署" in first.reason
    assert is_procedure_question("如何实现微调")
    assert is_procedure_question("我现在想对一个模型进行微调，我该怎么做")
    assert not is_procedure_question("RAG 和微调如何选择")
    assert is_fine_tuning_question("如何用 QLoRA 微调模型")
    assert not is_fine_tuning_question("如何部署向量数据库")

    fastapi = plan_query(settings, "FastAPI 如何配置")
    assert fastapi.route == "multi_hop"
    assert "操作型问题" in fastapi.reason

    ocr = plan_query(settings, "扫描 PDF 的表格如何识别并录入 RAG")
    assert ocr.route == "multi_hop"
    assert "操作型问题" in ocr.reason
