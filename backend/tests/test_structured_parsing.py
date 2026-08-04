import io

import fitz
from docx import Document

from backend.rag import document_loader
from backend.rag.document_loader import ParserOptions, parse_document


def test_docx_table_preserves_markdown_structure():
    document = Document()
    document.add_heading("模型对比", level=1)
    table = document.add_table(rows=3, cols=2)
    for cell, text in zip(
        [cell for row in table.rows for cell in row.cells],
        ["模型", "用途", "BGE-M3", "向量召回", "Reranker", "精排"],
        strict=True,
    ):
        cell.text = text
    buffer = io.BytesIO()
    document.save(buffer)

    parsed = parse_document("models.docx", buffer.getvalue())
    text = "\n".join(section.text for section in parsed.sections)
    assert "[表格; 行数=3; 列数=2]" in text
    assert "| 模型 | 用途 |" in text
    assert "| BGE-M3 | 向量召回 |" in text


def test_scanned_pdf_uses_ocr_when_page_has_no_text(monkeypatch):
    pdf = fitz.open()
    pdf.new_page()
    data = pdf.tobytes()
    monkeypatch.setattr(document_loader, "_ocr_page_text", lambda _page, _options: "扫描页通过 OCR 识别得到的人工智能知识文本，内容足够用于检索。")

    parsed = document_loader.parse_pdf(data, ParserOptions(ocr_enabled=True, table_extraction_enabled=False))
    assert parsed.sections
    assert "OCR" in " ".join(parsed.warnings)
    assert "人工智能知识文本" in parsed.sections[0].text
