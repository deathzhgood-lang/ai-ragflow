import io

import fitz
from PIL import Image, ImageDraw

from backend.rag.document_loader import ParserOptions, parse_pdf


def test_rapidocr_recognizes_image_only_pdf():
    image = Image.new("RGB", (1400, 260), "white")
    draw = ImageDraw.Draw(image)
    draw.text((60, 80), "Artificial Intelligence OCR Knowledge Base 2026", fill="black", font_size=54)
    png = io.BytesIO()
    image.save(png, format="PNG")

    pdf = fitz.open()
    page = pdf.new_page(width=700, height=130)
    page.insert_image(page.rect, stream=png.getvalue())
    parsed = parse_pdf(
        pdf.tobytes(),
        ParserOptions(ocr_enabled=True, ocr_language="eng", ocr_dpi=200, table_extraction_enabled=False),
    )
    text = " ".join(section.text for section in parsed.sections).lower()
    assert "artificial intelligence" in text
    assert "knowledge base" in text
