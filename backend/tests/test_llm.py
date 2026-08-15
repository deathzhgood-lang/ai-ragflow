from types import SimpleNamespace

import httpx

from backend.rag.generation import _merge_continuation, _sanitize_citations, answer_question
from backend.rag.retrieval import SearchHit


def _response(content: str, finish_reason: str) -> httpx.Response:
    return httpx.Response(
        200,
        request=httpx.Request("POST", "https://example.test/chat/completions"),
        json={
            "choices": [
                {
                    "message": {"content": content},
                    "finish_reason": finish_reason,
                }
            ]
        },
    )


def test_answer_continues_once_when_model_hits_length_limit(monkeypatch):
    responses = iter([_response("第一部分尚未结束", "length"), _response("续写并完整结束。", "stop")])
    calls = []

    def fake_post(*args, **kwargs):
        calls.append(kwargs)
        return next(responses)

    monkeypatch.setattr("backend.rag.generation.httpx.post", fake_post)
    settings = SimpleNamespace(
        api_key="test-key",
        api_base="https://example.test",
        llm_model="test-model",
        llm_max_tokens=1800,
        llm_max_continuations=1,
    )

    answer, mode = answer_question(settings, "请完整回答三个部分", [], [])

    assert mode == "api"
    assert answer == "第一部分尚未结束\n续写并完整结束。"
    assert len(calls) == 2
    assert calls[0]["json"]["max_tokens"] == 1800
    assert calls[1]["json"]["messages"][-2] == {"role": "assistant", "content": "第一部分尚未结束"}


def test_merge_continuation_removes_repeated_section_heading_and_label():
    first = """4. **评测**
内容。

5. **安全治理**
   - **应对**："""
    second = """5. **安全治理（续）**
   - **应对**：部署最小权限和审批机制 [3]。

6. **可观测性**
记录日志。"""

    merged = _merge_continuation(first, second)

    assert "安全治理（续）" not in merged
    assert merged.count("**应对**") == 1
    assert "部署最小权限和审批机制 [3]。" in merged
    assert "6. **可观测性**" in merged


def test_merge_continuation_removes_exact_character_overlap():
    assert _merge_continuation("第一段已经回答。共同片段", "共同片段，继续回答。") == "第一段已经回答。共同片段\n，继续回答。"


def _hit(index: int) -> SearchHit:
    return SearchHit(
        chunk_id=f"chunk-{index}",
        document_id="doc-1",
        document_name="demo.md",
        chunk_index=index,
        heading=None,
        page_start=None,
        page_end=None,
        content=f"第 {index + 1} 条知识库证据。",
        score=0.9,
        semantic_score=0.8,
        keyword_score=0.7,
    )


def test_sanitize_citations_discards_lines_pointing_past_returned_sources():
    answer = "无引用开场。\n有效结论 [1]\n越界内容 [3]\n另一条有效结论 [2]"

    sanitized = _sanitize_citations(answer, [_hit(0), _hit(1)])

    assert sanitized == "有效结论 [1]\n另一条有效结论 [2]"
    assert "[3]" not in sanitized


def test_sanitize_citations_keeps_structural_headings_with_supported_lines():
    answer = (
        "### 排查顺序\n"
        "1. 检查刷新请求 [1]\n"
        "没有引用的推测\n\n"
        "**解决方案**\n"
        "1. 增加单飞机制 [2]"
    )

    sanitized = _sanitize_citations(answer, [_hit(0), _hit(1)])

    assert "### 排查顺序" in sanitized
    assert "**解决方案**" in sanitized
    assert "没有引用的推测" not in sanitized
    assert "检查刷新请求 [1]" in sanitized
    assert "增加单飞机制 [2]" in sanitized


def test_sanitize_citations_drops_dangling_numbered_label():
    answer = "### 验证与回滚\n1. 验证请求恢复 [1]\n2. **回滚步骤**："

    sanitized = _sanitize_citations(answer, [_hit(0)])

    assert "### 验证与回滚" in sanitized
    assert "验证请求恢复 [1]" in sanitized
    assert "回滚步骤" not in sanitized


def test_sanitize_citations_drops_trailing_empty_heading():
    answer = "### 解决方案\n执行明确修复 [1]\n\n**继续实施所需信息：**"

    sanitized = _sanitize_citations(answer, [_hit(0)])

    assert sanitized == "### 解决方案\n执行明确修复 [1]"


def test_sanitize_citations_falls_back_to_extract_when_model_has_no_valid_citation():
    sanitized = _sanitize_citations("模型给出了没有引用的回答。", [_hit(0)])

    assert sanitized.endswith("[1]")
    assert "第 1 条知识库证据" in sanitized
