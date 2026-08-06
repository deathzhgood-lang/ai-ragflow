from backend.agent.router import classify_intent
from backend.agent.workflow import RouterAgent
from backend.core.config import get_settings
from backend.rag.pipeline import RAGService


def test_router_intent_rules_are_explicit_and_conservative():
    assert classify_intent("你好").intent == "casual_chat"
    assert classify_intent("你好，请用一句话介绍自己").intent == "casual_chat"
    assert classify_intent("请简单介绍一下你自己").intent == "casual_chat"
    assert classify_intent("你好，RAG 是什么？").intent == "knowledge_query"
    assert classify_intent("请总结这份文档").intent == "document_summary"
    assert (
        classify_intent("总结一下 RAG 的核心流程").intent
        == "knowledge_query"
    )
    assert classify_intent("RAG 为什么需要重排？").intent == "knowledge_query"
    assert (
        classify_intent("概括核心内容", ["document-id"]).intent
        == "document_summary"
    )
    assert classify_intent("登录接口返回 401 怎么排查？").domain == "troubleshooting"
    assert classify_intent("FastAPI 接口如何配置鉴权？").domain == "api"
    assert classify_intent("退款审批流程是什么？").domain == "product"
    assert classify_intent("RAG 系统如何部署？").answer_template == "technical"


def test_router_agent_executes_three_fixed_workflows(tmp_path, monkeypatch):
    monkeypatch.setenv("RAG_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MODEL_CACHE_DIR", str(tmp_path / "models"))
    monkeypatch.setenv("EMBEDDING_BACKEND", "hash")
    monkeypatch.setenv("RERANKER_ENABLED", "false")
    monkeypatch.setenv("QUERY_REWRITE_ENABLED", "false")
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    service = RAGService(get_settings())
    try:
        content = (
            "# RAG 定义\n"
            "RAG 使用外部知识库证据增强大模型回答。\n\n"
            "# 检索流程\n"
            "系统先执行向量检索与 BM25，再使用 RRF 融合候选结果。\n\n"
            "# 生成流程\n"
            "模型根据检索证据生成带引用的回答。"
        )
        document, _duplicate = service.ingest(
            "RAG企业方案.md",
            content.encode("utf-8"),
        )
        agent = RouterAgent(service)

        casual = agent.execute("你好", [])
        assert casual.router.intent == "casual_chat"
        assert casual.hits == []
        assert not casual.grounded

        knowledge = agent.execute("RAG 如何使用知识库证据？", [])
        assert knowledge.router.intent == "knowledge_query"
        assert knowledge.hits
        assert knowledge.grounded

        summary = agent.execute(
            "请总结这份文档",
            [],
            document_ids=[document["id"]],
        )
        assert summary.router.intent == "document_summary"
        assert summary.grounded
        assert summary.hits
        assert {hit.document_id for hit in summary.hits} == {document["id"]}

        unresolved = agent.execute("请总结这份文档", [])
        assert unresolved.router.intent == "document_summary"
        # A single-document knowledge base can be resolved without ambiguity.
        assert unresolved.grounded
    finally:
        service.close()


def test_domain_router_selects_troubleshooting_answer_template(tmp_path, monkeypatch):
    monkeypatch.setenv("RAG_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MODEL_CACHE_DIR", str(tmp_path / "models"))
    monkeypatch.setenv("EMBEDDING_BACKEND", "hash")
    monkeypatch.setenv("RERANKER_ENABLED", "false")
    monkeypatch.setenv("QUERY_REWRITE_ENABLED", "false")
    service = RAGService(get_settings())
    service.ingest(
        "redis-runbook.md",
        "# Redis 超时\nRedis 连接超时时先检查地址、端口和网络访问控制。".encode(),
    )
    captured = {}

    def fake_answer(_settings, _question, _history, _hits, **kwargs):
        captured["system_prompt"] = kwargs.get("system_prompt")
        return "按证据执行排查。[1]", "api"

    monkeypatch.setattr("backend.rag.pipeline.answer_question", fake_answer)
    result = RouterAgent(service).execute("Redis 连接超时如何排查？", [])

    assert result.router.domain == "troubleshooting"
    assert result.router.answer_template == "troubleshooting"
    assert "故障排查助手" in captured["system_prompt"]
