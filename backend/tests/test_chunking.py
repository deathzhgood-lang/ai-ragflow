from backend.rag.chunking import chunk_sections
from backend.rag.document_loader import ParsedSection


def test_chunking_keeps_heading_and_limits_size():
    text = "。".join(f"这是第{i}条测试内容，包含明确的制度说明" for i in range(80)) + "。"
    chunks = chunk_sections([ParsedSection(text=text, page=3, heading="第三章 测试制度")], 420, 60)
    assert len(chunks) > 2
    assert all(chunk.content.startswith("第三章 测试制度") for chunk in chunks)
    assert all(chunk.page_start == 3 for chunk in chunks)
    assert max(chunk.char_count for chunk in chunks) <= 500


def test_empty_sections_return_no_chunks():
    assert chunk_sections([]) == []
