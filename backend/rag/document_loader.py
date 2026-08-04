from __future__ import annotations

import io
import re
import threading
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import fitz
from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph


SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".md", ".markdown", ".txt"}
_RAPID_OCR = None
_RAPID_OCR_LOCK = threading.Lock()


@dataclass
class ParsedSection:
    text: str
    page: int | None = None
    heading: str | None = None


@dataclass
class ParsedDocument:
    sections: list[ParsedSection]
    page_count: int
    warnings: list[str]


@dataclass(frozen=True)
class ParserOptions:
    ocr_enabled: bool = True
    ocr_language: str = "chi_sim+eng"
    ocr_dpi: int = 200
    table_extraction_enabled: bool = True


HEADING_RE = re.compile(
    r"^(?:#{1,6}\s+.+|第[一二三四五六七八九十百千万0-9]+[章节篇部]\s*.+|[一二三四五六七八九十]+[、.．]\s*.+|\d+(?:\.\d+){0,3}[、.．\s]+\S.+)$"
)

PDF_NOISE_RE = re.compile(
    r"(?:网络首发|录用定稿|在线出版|首发网址|中国知网|www\.cnki\.net|doi\s*[:：]|"
    r"收稿日期|基金项目|作者简介|通讯作者)",
    re.IGNORECASE,
)
HEADING_NOISE_RE = re.compile(
    r"(?:大学|学院|研究院|实验室|有限公司|journal|issn|e-?mail|@|doi\s*[:：]|"
    r"https?://|www\.)",
    re.IGNORECASE,
)


def _clean_text(text: str) -> str:
    text = text.replace("\u00a0", " ").replace("\u200b", "")
    text = re.sub(r"(?<=\w)-\n(?=\w)", "", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _decode_text(data: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gb18030", "utf-16"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _is_heading_line(line: str) -> bool:
    value = line.strip()
    if not HEADING_RE.match(value):
        return False
    if value.startswith("#"):
        return len(value) <= 120
    if re.match(r"^\d+(?:\.\d+)?\s*[%％]", value):
        return False
    if re.match(r"^\d{2}\.\d{4,}/", value, re.IGNORECASE):
        return False
    if not re.search(r"[A-Za-z\u3400-\u9fff]", value):
        return False
    if len(value) > 56 or HEADING_NOISE_RE.search(value):
        return False
    # 学术论文中的作者单位、页眉和正文句子经常以编号开头，不能误当章节标题。
    if re.search(r"[,，;；。！？!?]", value):
        return False
    if re.search(r"\b\d{6}\)?$", value):
        return False
    return True


def _split_heading_sections(text: str, page: int | None = None) -> list[ParsedSection]:
    sections: list[ParsedSection] = []
    current_heading: str | None = None
    buffer: list[str] = []

    def flush() -> None:
        nonlocal buffer
        content = _clean_text("\n".join(buffer))
        if content:
            sections.append(ParsedSection(content, page, current_heading))
        buffer = []

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            buffer.append("")
            continue
        if _is_heading_line(line):
            flush()
            current_heading = line.lstrip("#").strip()
        else:
            buffer.append(line)
    flush()
    return sections


def _remove_repeated_pdf_margins(pages: list[str]) -> list[str]:
    if len(pages) < 3:
        return pages
    candidates: Counter[str] = Counter()
    per_page_lines: list[list[str]] = []
    for text in pages:
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        per_page_lines.append(lines)
        for line in set(lines[:2] + lines[-2:]):
            if 2 <= len(line) <= 100:
                candidates[line] += 1
    threshold = max(3, int(len(pages) * 0.6))
    repeated = {line for line, count in candidates.items() if count >= threshold}
    if not repeated:
        return pages
    return ["\n".join(line for line in lines if line not in repeated) for lines in per_page_lines]


def _pdf_page_text(page: fitz.Page) -> tuple[str, bool]:
    """按版面块恢复阅读顺序；双栏页面按左栏后右栏输出。"""
    blocks: list[tuple[float, float, float, float, str]] = []
    for block in page.get_text("blocks"):
        if len(block) >= 7 and int(block[6]) != 0:
            continue
        x0, y0, x1, y1, raw_text = block[:5]
        text = _clean_text(str(raw_text))
        if text:
            blocks.append((float(x0), float(y0), float(x1), float(y1), text))
    if not blocks:
        return "", False

    width = max(float(page.rect.width), 1.0)
    midpoint = width / 2.0
    column_blocks = [item for item in blocks if (item[2] - item[0]) < width * 0.68]
    left_count = sum(1 for item in column_blocks if (item[0] + item[2]) / 2 < midpoint)
    right_count = sum(1 for item in column_blocks if (item[0] + item[2]) / 2 >= midpoint)
    is_two_column = left_count >= 2 and right_count >= 2

    if not is_two_column:
        ordered = sorted(blocks, key=lambda item: (round(item[1], 1), item[0]))
        return _clean_text("\n".join(item[4] for item in ordered)), False

    full_width = [item for item in blocks if item not in column_blocks]
    narrow = [item for item in blocks if item in column_blocks]
    ordered_text: list[str] = []
    lower_bound = float("-inf")
    for separator in sorted(full_width, key=lambda item: (item[1], item[0])):
        region = [item for item in narrow if lower_bound <= item[1] < separator[1]]
        left = sorted((item for item in region if (item[0] + item[2]) / 2 < midpoint), key=lambda item: (item[1], item[0]))
        right = sorted((item for item in region if (item[0] + item[2]) / 2 >= midpoint), key=lambda item: (item[1], item[0]))
        ordered_text.extend(item[4] for item in [*left, *right])
        ordered_text.append(separator[4])
        lower_bound = separator[3]
    remaining = [item for item in narrow if item[1] >= lower_bound]
    left = sorted((item for item in remaining if (item[0] + item[2]) / 2 < midpoint), key=lambda item: (item[1], item[0]))
    right = sorted((item for item in remaining if (item[0] + item[2]) / 2 >= midpoint), key=lambda item: (item[1], item[0]))
    ordered_text.extend(item[4] for item in [*left, *right])
    return _clean_text("\n".join(ordered_text)), True


def _remove_pdf_front_matter_noise(text: str, page_number: int) -> str:
    if page_number > 2:
        return text
    notice = re.search(r"(?:网络首发声明|录用定稿说明|网络首发说明)", text)
    if notice:
        abstract = re.search(r"(?:^|\n)\s*摘\s*要\s*[:：]", text)
        if not abstract:
            return ""
        # 同页同时包含出版声明与论文正文时，从摘要前保留少量标题/作者信息。
        text = text[max(0, abstract.start() - 360) :]
    lines = []
    for line in text.splitlines():
        value = line.strip()
        if value and PDF_NOISE_RE.search(value):
            continue
        lines.append(line)
    return _clean_text("\n".join(lines))


def _markdown_table(rows: list[list[str | None]], label: str = "表格") -> str:
    cleaned = [[_clean_text(str(cell or "")).replace("|", "\\|") for cell in row] for row in rows]
    cleaned = [row for row in cleaned if any(row)]
    if not cleaned:
        return ""
    width = max(len(row) for row in cleaned)
    normalized = [row + [""] * (width - len(row)) for row in cleaned]
    lines = [f"[{label}; 行数={len(normalized)}; 列数={width}]", "| " + " | ".join(normalized[0]) + " |"]
    lines.append("| " + " | ".join(["---"] * width) + " |")
    lines.extend("| " + " | ".join(row) + " |" for row in normalized[1:])
    return "\n".join(lines)


def _extract_pdf_tables(page: fitz.Page) -> list[str]:
    """Extract PDF table cells while preserving their row/column relationships."""
    try:
        finder = page.find_tables()
    except Exception:
        return []
    results: list[str] = []
    for index, table in enumerate(getattr(finder, "tables", []), start=1):
        try:
            formatted = _markdown_table(table.extract(), f"表格 {index}")
        except Exception:
            continue
        if formatted:
            results.append(formatted)
    return results


def _ocr_page_text(page: fitz.Page, options: ParserOptions) -> str:
    """Prefer bundled RapidOCR and fall back to PyMuPDF's Tesseract bridge."""
    rapid_error: Exception | None = None
    try:
        global _RAPID_OCR
        import numpy as np
        from rapidocr import RapidOCR

        with _RAPID_OCR_LOCK:
            if _RAPID_OCR is None:
                _RAPID_OCR = RapidOCR()
        scale = options.ocr_dpi / 72.0
        pixmap = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
        image = np.frombuffer(pixmap.samples, dtype=np.uint8).reshape(pixmap.height, pixmap.width, pixmap.n)
        if image.shape[2] >= 3:
            image = image[:, :, :3][:, :, ::-1]
        result = _RAPID_OCR(image)
        boxes = getattr(result, "boxes", None)
        texts = list(getattr(result, "txts", None) or [])
        if texts:
            if boxes is not None and len(boxes) == len(texts):
                ordered = sorted(zip(boxes, texts), key=lambda item: (float(item[0][0][1]), float(item[0][0][0])))
                texts = [text for _box, text in ordered]
            return _clean_text("\n".join(texts))
    except Exception as exc:
        rapid_error = exc

    try:
        text_page = page.get_textpage_ocr(
            language=options.ocr_language,
            dpi=options.ocr_dpi,
            full=True,
        )
        return _clean_text(page.get_text("text", textpage=text_page, sort=True))
    except Exception as tesseract_error:
        if rapid_error:
            raise RuntimeError(f"RapidOCR: {rapid_error}; Tesseract: {tesseract_error}") from tesseract_error
        raise


def parse_pdf(data: bytes, options: ParserOptions | None = None) -> ParsedDocument:
    options = options or ParserOptions()
    warnings: list[str] = []
    try:
        pdf = fitz.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise ValueError(f"PDF 文件无法打开：{exc}") from exc
    if pdf.is_encrypted and not pdf.authenticate(""):
        raise ValueError("PDF 已加密，请先移除密码后再上传。")

    extracted: list[tuple[str, bool]] = []
    ocr_pages: list[int] = []
    ocr_failures: list[str] = []
    table_count = 0
    for page_number, page in enumerate(pdf, start=1):
        text, two_column = _pdf_page_text(page)
        if len(re.sub(r"\s", "", text)) < 30 and options.ocr_enabled:
            try:
                ocr_text = _ocr_page_text(page, options)
                if len(re.sub(r"\s", "", ocr_text)) > len(re.sub(r"\s", "", text)):
                    text = ocr_text
                    ocr_pages.append(page_number)
            except Exception as exc:
                ocr_failures.append(f"第 {page_number} 页: {exc}")
        if options.table_extraction_enabled:
            tables = _extract_pdf_tables(page)
            if tables:
                table_count += len(tables)
                text = _clean_text(text + "\n\n" + "\n\n".join(tables))
        extracted.append((text, two_column))
    pages = [_remove_pdf_front_matter_noise(text, index + 1) for index, (text, _two_column) in enumerate(extracted)]
    pages = _remove_repeated_pdf_margins(pages)
    low_text_pages = [str(index + 1) for index, text in enumerate(pages) if len(re.sub(r"\s", "", text)) < 30]
    total_chars = sum(len(re.sub(r"\s", "", text)) for text in pages)
    if not pages or total_chars < 20:
        detail = f" OCR 执行失败：{ocr_failures[0]}" if ocr_failures else ""
        raise ValueError(f"PDF 中未检测到可检索文本，且 OCR 未能获得有效内容。{detail}")
    if ocr_pages:
        warnings.append("已对第 " + "、".join(map(str, ocr_pages)) + " 页执行 OCR。")
    if ocr_failures:
        warnings.append("部分页面 OCR 不可用；请确认已安装 Tesseract 及对应语言包。" + ocr_failures[0])
    if table_count:
        warnings.append(f"已识别 {table_count} 个 PDF 表格并保留行列结构。")
    if low_text_pages:
        display = "、".join(low_text_pages[:12])
        suffix = "等" if len(low_text_pages) > 12 else ""
        warnings.append(f"第 {display} 页{suffix}提取到的文字较少，可能包含扫描图片或空白页。")
    two_column_pages = [str(index + 1) for index, (_text, detected) in enumerate(extracted) if detected]
    if two_column_pages:
        display = "、".join(two_column_pages[:12])
        suffix = "等" if len(two_column_pages) > 12 else ""
        warnings.append(f"已对第 {display} 页{suffix}应用双栏阅读顺序恢复。")

    sections: list[ParsedSection] = []
    for page_number, text in enumerate(pages, start=1):
        if text:
            sections.extend(_split_heading_sections(text, page_number))
    return ParsedDocument(sections=sections, page_count=len(pdf), warnings=warnings)


def _iter_docx_blocks(document: Document):
    body = document.element.body
    for child in body.iterchildren():
        if child.tag.endswith("}p"):
            yield Paragraph(child, document)
        elif child.tag.endswith("}tbl"):
            yield Table(child, document)


def parse_docx(data: bytes, options: ParserOptions | None = None) -> ParsedDocument:
    options = options or ParserOptions()
    try:
        document = Document(io.BytesIO(data))
    except Exception as exc:
        raise ValueError(f"Word 文件无法打开：{exc}") from exc

    sections: list[ParsedSection] = []
    heading: str | None = None
    buffer: list[str] = []

    def flush() -> None:
        nonlocal buffer
        text = _clean_text("\n\n".join(buffer))
        if text:
            sections.append(ParsedSection(text=text, heading=heading))
        buffer = []

    for block in _iter_docx_blocks(document):
        if isinstance(block, Paragraph):
            text = _clean_text(block.text)
            if not text:
                continue
            style_name = (block.style.name or "").lower() if block.style else ""
            is_heading = style_name.startswith("heading") or style_name.startswith("标题") or _is_heading_line(text)
            if is_heading and len(text) <= 120:
                flush()
                heading = text
            else:
                buffer.append(text)
        elif options.table_extraction_enabled:
            rows = [[_clean_text(cell.text) for cell in row.cells] for row in block.rows]
            rows = [row for row in rows if any(row)]
            if rows:
                buffer.append(_markdown_table(rows))
    flush()
    if not sections:
        raise ValueError("Word 文件中未检测到可检索文本。")
    return ParsedDocument(sections=sections, page_count=0, warnings=[])


def parse_plain(data: bytes) -> ParsedDocument:
    text = _clean_text(_decode_text(data))
    if not text:
        raise ValueError("文件中没有可检索文本。")
    return ParsedDocument(sections=_split_heading_sections(text), page_count=0, warnings=[])


def parse_document(filename: str, data: bytes, options: ParserOptions | None = None) -> ParsedDocument:
    extension = Path(filename).suffix.lower()
    if extension not in SUPPORTED_EXTENSIONS:
        supported = "、".join(sorted(SUPPORTED_EXTENSIONS))
        raise ValueError(f"暂不支持 {extension or '无扩展名'} 文件，可上传：{supported}")
    if extension == ".pdf":
        return parse_pdf(data, options)
    if extension == ".docx":
        return parse_docx(data, options)
    return parse_plain(data)
