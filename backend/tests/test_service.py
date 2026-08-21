from backend.core.config import get_settings
from backend.rag.pipeline import RAGService
from backend.rag.retrieval import SearchHit


def test_end_to_end_ingest_search_and_extractive_answer(tmp_path, monkeypatch):
    monkeypatch.setenv("RAG_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MODEL_CACHE_DIR", str(tmp_path / "models"))
    monkeypatch.setenv("EMBEDDING_BACKEND", "hash")
    monkeypatch.setenv("RERANKER_ENABLED", "false")
    monkeypatch.setenv("QUERY_REWRITE_ENABLED", "false")
    monkeypatch.setenv("USE_LOCAL_EMBEDDINGS", "true")
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    service = RAGService(get_settings())
    content = "# 年假制度\n工作满五年但不满十年的员工，每年享有10天年假。\n\n# 安全制度\n设备遗失应在30分钟内上报。"
    document, duplicate = service.ingest("制度.md", content.encode("utf-8"))
    assert not duplicate
    assert document["chunk_count"] == 2

    hits = service.search("工作六年有几天年假", top_k=3)
    assert hits
    assert "10天年假" in hits[0].content

    answer, sources, grounded, mode = service.chat("工作六年有几天年假", [], top_k=3)
    assert grounded
    assert sources
    assert mode == "extractive-demo"
    assert "10天年假" in answer


def test_multi_entity_chat_uses_exact_entity_subqueries(tmp_path, monkeypatch):
    monkeypatch.setenv("RAG_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MODEL_CACHE_DIR", str(tmp_path / "models"))
    monkeypatch.setenv("EMBEDDING_BACKEND", "hash")
    monkeypatch.setenv("RERANKER_ENABLED", "false")
    monkeypatch.setenv("QUERY_REWRITE_ENABLED", "true")
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    service = RAGService(get_settings())
    service.ingest("placeholder.md", b"# placeholder\nknowledge")
    captured = {}

    def fake_search(
        query,
        top_k,
        document_ids,
        alternate_queries,
        candidate_limit,
        use_reranker,
    ):
        captured["queries"] = alternate_queries
        captured["use_reranker"] = use_reranker
        return []

    service.retriever.search = fake_search
    _answer, _hits, _grounded, _mode, plan = service.chat_detailed(
        "FastAPI、Qdrant、PyTorch 和 MLflow 分别承担什么职责？",
        [],
    )

    assert plan.route == "multi_hop"
    assert captured["queries"] == ["FastAPI", "Qdrant", "PyTorch", "MLflow"]
    assert captured["use_reranker"] is False


def test_multi_entity_chat_aligns_evidence_to_named_entities(tmp_path, monkeypatch):
    monkeypatch.setenv("RAG_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MODEL_CACHE_DIR", str(tmp_path / "models"))
    monkeypatch.setenv("EMBEDDING_BACKEND", "hash")
    monkeypatch.setenv("RERANKER_ENABLED", "false")
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    service = RAGService(get_settings())
    service.ingest("placeholder.md", b"# placeholder\nknowledge")

    def hit(index, name):
        return SearchHit(
            chunk_id=f"chunk-{index}",
            document_id=f"document-{index}",
            document_name=name,
            chunk_index=0,
            heading=None,
            page_start=None,
            page_end=None,
            content="x" * 700,
            score=0.8,
            semantic_score=0.7,
            keyword_score=1.0,
        )

    service.retriever.search = lambda *args, **kwargs: [
        hit(1, "mlflow_official_readme.md"),
        hit(2, "unrelated_enterprise_architecture.pdf"),
        hit(3, "qdrant_official_readme.md"),
        hit(4, "fastapi_official_readme.md"),
        hit(5, "pytorch_official_readme.md"),
    ]
    captured = {}

    def fake_answer(_settings, question, _history, hits, **_kwargs):
        captured["question"] = question
        captured["hits"] = hits
        return "aligned", "extractive-demo"

    monkeypatch.setattr("backend.rag.pipeline.answer_question", fake_answer)
    answer, hits, grounded, _mode, _plan = service.chat_detailed(
        "FastAPI、Qdrant、PyTorch 和 MLflow 分别承担什么职责？",
        [],
    )

    assert answer == "aligned"
    assert grounded is True
    assert [item.document_name for item in hits] == [
        "fastapi_official_readme.md",
        "qdrant_official_readme.md",
        "pytorch_official_readme.md",
        "mlflow_official_readme.md",
    ]
    assert [item.document_name for item in captured["hits"]] == [
        item.document_name for item in hits
    ]
    assert all(len(item.content) == 520 for item in captured["hits"])
    assert "[1] FastAPI" in captured["question"]


def test_procedure_chat_uses_controlled_queries_and_ignores_old_answer(tmp_path, monkeypatch):
    monkeypatch.setenv("RAG_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MODEL_CACHE_DIR", str(tmp_path / "models"))
    monkeypatch.setenv("EMBEDDING_BACKEND", "hash")
    monkeypatch.setenv("RERANKER_ENABLED", "true")
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    service = RAGService(get_settings())
    service.ingest("placeholder.md", b"# placeholder\nknowledge")
    captured = {}
    evidence = SearchHit(
        chunk_id="procedure",
        document_id="procedure-document",
        document_name="11_大模型微调实战指南.md",
        chunk_index=0,
        heading="训练步骤",
        page_start=None,
        page_end=None,
        content="step " * 300,
        score=0.9,
        semantic_score=0.8,
        keyword_score=1.0,
    )

    def fake_search(*args, **kwargs):
        captured["alternate_queries"] = args[3]
        captured["use_reranker"] = kwargs["use_reranker"]
        return [evidence]

    def fake_answer(_settings, question, history, hits, **kwargs):
        captured["question"] = question
        captured["history"] = history
        captured["hits"] = hits
        captured["max_continuations"] = kwargs["max_continuations"]
        return "steps", "extractive-demo"

    service.retriever.search = fake_search
    monkeypatch.setattr("backend.rag.pipeline.answer_question", fake_answer)
    answer, _hits, grounded, _mode, plan = service.chat_detailed(
        "我现在想对一个模型进行微调，我该怎么做",
        [],
    )

    assert answer == "steps"
    assert grounded is True
    assert plan.route == "multi_hop"
    assert captured["use_reranker"] is False
    assert captured["history"] == []
    assert captured["max_continuations"] == 0
    assert "SFTTrainer" in captured["alternate_queries"][1]
    assert "可照着执行的微调清单" in captured["question"]
    assert len(captured["hits"][0].content) == 520


def test_fine_tuning_guide_uses_fast_verified_workflow(tmp_path, monkeypatch):
    monkeypatch.setenv("RAG_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MODEL_CACHE_DIR", str(tmp_path / "models"))
    monkeypatch.setenv("EMBEDDING_BACKEND", "hash")
    monkeypatch.setenv("RERANKER_ENABLED", "false")
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    service = RAGService(get_settings())
    content = """# 大模型微调实战指南
## 3. 准备和检查训练数据
使用 messages JSONL，并隔离训练、验证和测试集。
## 4. 安装训练环境
安装 TRL、PEFT、datasets 和 accelerate。
## 5. 使用 TRL 与 PEFT 进行 LoRA SFT
使用 SFTTrainer 和 LoraConfig 完成训练。
## 6. 显存不足时使用 QLoRA
使用 NF4 四比特配置降低显存。
## 7. 评测、保存与部署
比较基础模型和适配器，记录版本并灰度发布。
"""
    document, _duplicate = service.ingest(
        "11_大模型微调实战指南.md",
        content.encode("utf-8"),
    )
    guide_hit = SearchHit(
        chunk_id="retrieved-guide",
        document_id=document["id"],
        document_name=document["name"],
        chunk_index=0,
        heading="大模型微调实战指南",
        page_start=None,
        page_end=None,
        content="微调操作指南",
        score=0.95,
        semantic_score=0.9,
        keyword_score=1.0,
    )
    service.retriever.search = lambda *args, **kwargs: [guide_hit]

    def must_not_generate(*_args, **_kwargs):
        raise AssertionError("verified workflow should bypass repeated LLM generation")

    monkeypatch.setattr("backend.rag.pipeline.answer_question", must_not_generate)
    answer, hits, grounded, mode, plan = service.chat_detailed(
        "我现在想对一个模型进行微调，我该怎么做",
        [],
    )

    assert grounded is True
    assert mode == "extractive-demo"
    assert plan.route == "multi_hop"
    assert len(hits) == 5
    assert "pip install -U" in answer
    assert "r=16" in answer
    assert "基础模型名称" in answer


def test_generic_runbook_uses_quick_checklist_without_llm(tmp_path, monkeypatch):
    monkeypatch.setenv("RAG_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MODEL_CACHE_DIR", str(tmp_path / "models"))
    monkeypatch.setenv("EMBEDDING_BACKEND", "hash")
    monkeypatch.setenv("RERANKER_ENABLED", "false")
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    service = RAGService(get_settings())
    content = """# FastAPI 企业级配置实战指南
## 快速执行清单
1. 使用环境变量加载配置。\n2. 增加健康检查。\n3. 使用 TestClient 验收。
## 故障排查
遇到 422 时检查请求模型。
"""
    document, _duplicate = service.ingest(
        "12_FastAPI企业级配置实战指南.md",
        content.encode("utf-8"),
    )
    guide_hit = SearchHit(
        chunk_id="fastapi-guide",
        document_id=document["id"],
        document_name=document["name"],
        chunk_index=0,
        heading="FastAPI 企业级配置实战指南",
        page_start=None,
        page_end=None,
        content="FastAPI 配置步骤",
        score=0.95,
        semantic_score=0.9,
        keyword_score=1.0,
    )
    service.retriever.search = lambda *args, **kwargs: [guide_hit]

    def must_not_generate(*_args, **_kwargs):
        raise AssertionError("matched runbook should bypass repeated LLM generation")

    monkeypatch.setattr("backend.rag.pipeline.answer_question", must_not_generate)
    answer, hits, grounded, mode, plan = service.chat_detailed(
        "FastAPI 如何配置",
        [],
    )

    assert grounded is True
    assert mode == "extractive-demo"
    assert plan.route == "multi_hop"
    assert len(hits) == 1
    assert "健康检查" in answer
    assert "[1]" in answer


def test_procedure_expansion_adds_fix_and_validation_sections(tmp_path, monkeypatch):
    monkeypatch.setenv("RAG_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MODEL_CACHE_DIR", str(tmp_path / "models"))
    monkeypatch.setenv("EMBEDDING_BACKEND", "hash")
    monkeypatch.setenv("RERANKER_ENABLED", "false")
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    service = RAGService(get_settings())
    document, _duplicate = service.ingest(
        "登录故障.md",
        (
            "# 登录故障\n"
            "## 根因\n多个标签页并发刷新。\n"
            "## 修复\n使用 BroadcastChannel 协调刷新。\n"
            "## 验证\n运行 500 轮并发测试。\n"
            "## 回滚\n恢复上一稳定版本。\n"
        ).encode("utf-8"),
    )
    chunks = service.db.list_chunks(document["id"], "local-demo")
    root_cause = next(row for row in chunks if row["heading"] == "根因")
    primary = SearchHit(
        chunk_id=root_cause["id"],
        document_id=document["id"],
        document_name=document["name"],
        chunk_index=root_cause["chunk_index"],
        heading=root_cause["heading"],
        page_start=None,
        page_end=None,
        content=root_cause["content"],
        score=0.95,
        semantic_score=0.9,
        keyword_score=1.0,
    )

    expanded = service._expand_procedure_hits([primary], "local-demo")

    assert [hit.heading for hit in expanded] == ["根因", "修复", "验证", "回滚"]

    result = service._structured_incident_answer(expanded)
    assert result is not None
    answer, sources = result
    assert [hit.heading for hit in sources] == ["根因", "修复", "验证", "回滚"]
    assert "多个标签页并发刷新。 [1]" in answer
    assert "使用 BroadcastChannel 协调刷新。 [2]" in answer
    assert "运行 500 轮并发测试。 [3]" in answer
    assert "恢复上一稳定版本。 [4]" in answer
