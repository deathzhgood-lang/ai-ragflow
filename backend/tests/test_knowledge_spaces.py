from backend.core.config import get_settings
from backend.knowledge.service import KnowledgeService
from backend.rag.pipeline import RAGService


def _service(tmp_path, monkeypatch):
    monkeypatch.setenv("RAG_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MODEL_CACHE_DIR", str(tmp_path / "models"))
    monkeypatch.setenv("EMBEDDING_BACKEND", "hash")
    monkeypatch.setenv("RERANKER_ENABLED", "false")
    monkeypatch.setenv("QUERY_REWRITE_ENABLED", "false")
    monkeypatch.setenv("AUTH_ENABLED", "false")
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    return RAGService(get_settings())


def test_space_metadata_and_retrieval_scope(tmp_path, monkeypatch):
    service = _service(tmp_path, monkeypatch)
    knowledge = KnowledgeService(service.db)
    backend_space = knowledge.create_space(
        "local-demo",
        name="Backend Docs",
        type="engineering",
        description="后端接口与故障知识",
    )
    product_space = knowledge.create_space(
        "local-demo",
        name="Product Docs",
        type="product",
        description="产品规则与流程",
    )

    backend_doc, _ = service.ingest(
        "redis-runbook.md",
        "# Redis 故障\n连接失败时检查地址、端口和访问控制列表。".encode(),
        metadata={
            "space_id": backend_space["id"],
            "document_version": "v2.1",
            "author": "平台组",
            "tags": ["Redis", "故障排查"],
        },
    )
    product_doc, _ = service.ingest(
        "refund.md",
        "# 退款流程\n退款申请由产品运营审核后进入财务流程。".encode(),
        metadata={"space_id": product_space["id"], "document_version": "v1.0"},
    )

    assert backend_doc["space_name"] == "Backend Docs"
    assert backend_doc["document_version"] == "v2.1"
    assert backend_doc["tags"] == ["Redis", "故障排查"]
    unchanged, duplicate = service.update(
        backend_doc["id"],
        "redis-runbook.md",
        "# Redis 故障\n连接失败时检查地址、端口和访问控制列表。".encode(),
    )
    assert duplicate is True
    assert unchanged["space_id"] == backend_space["id"]
    assert unchanged["document_version"] == "v2.1"
    assert knowledge.resolve_document_scope(
        "local-demo", [backend_space["id"]], None
    ) == [backend_doc["id"]]
    assert knowledge.resolve_document_scope(
        "local-demo", [backend_space["id"]], [product_doc["id"]]
    ) == []

    hits = service.search(
        "Redis 连接失败",
        top_k=3,
        document_ids=[backend_doc["id"]],
    )
    assert hits
    assert all(hit.space_id == backend_space["id"] for hit in hits)
    assert hits[0].document_version == "v2.1"


def test_knowledge_spaces_are_isolated_by_owner(tmp_path, monkeypatch):
    service = _service(tmp_path, monkeypatch)
    knowledge = KnowledgeService(service.db)
    service.db.ensure_user("tenant-a", "租户 A", "admin")
    service.db.ensure_user("tenant-b", "租户 B", "admin")
    private_space = knowledge.create_space(
        "tenant-a", name="Private API", type="api"
    )

    assert private_space["id"] in {
        item["id"] for item in knowledge.list_spaces("tenant-a")
    }
    assert private_space["id"] not in {
        item["id"] for item in knowledge.list_spaces("tenant-b")
    }
    try:
        knowledge.get_space("tenant-b", private_space["id"])
    except KeyError:
        pass
    else:
        raise AssertionError("其他租户不应访问私有知识域")


def test_space_rbac_allows_shared_tenant_without_cross_tenant_leak(tmp_path, monkeypatch):
    service = _service(tmp_path, monkeypatch)
    knowledge = KnowledgeService(service.db)
    service.db.ensure_user("lead", "研发负责人", "admin", "enterprise-a")
    service.db.ensure_user("developer", "研发成员", "viewer", "enterprise-a")
    service.db.ensure_user("outsider", "外部用户", "admin", "enterprise-b")

    api_space = knowledge.create_space(
        "enterprise-a",
        name="API Docs",
        type="api",
        owner_user_id="lead",
    )
    document, _ = service.ingest(
        "auth-api.md",
        "# 登录接口\n登录接口返回 401 时检查 Authorization 请求头。".encode(),
        owner_id="enterprise-a",
        metadata={"space_id": api_space["id"]},
    )

    assert knowledge.list_spaces("enterprise-a", "developer", "viewer")
    assert api_space["id"] not in {
        item["id"]
        for item in knowledge.list_spaces("enterprise-a", "developer", "viewer")
    }
    knowledge.grant_permission(
        "enterprise-a",
        api_space["id"],
        "lead",
        "admin",
        subject_type="user",
        subject_id="developer",
        permission="viewer",
    )
    selected = knowledge.resolve_document_scope(
        "enterprise-a",
        None,
        None,
        "developer",
        "viewer",
        ("api",),
    )
    assert selected == [document["id"]]

    try:
        knowledge.get_space(
            "enterprise-b", api_space["id"], "outsider", "admin"
        )
    except KeyError:
        pass
    else:
        raise AssertionError("不同企业租户不能访问同一知识域")
