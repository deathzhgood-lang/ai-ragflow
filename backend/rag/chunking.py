from __future__ import annotations

import re
from dataclasses import dataclass

from .document_loader import ParsedSection


SENTENCE_BOUNDARY = re.compile(r"(?<=[。！？!?；;：:\n])")


@dataclass
class TextChunk:
    index: int
    content: str
    heading: str | None
    page_start: int | None
    page_end: int | None
    char_count: int


def _split_long_piece(text: str, max_chars: int) -> list[str]:
    if len(text) <= max_chars:
        return [text]
    pieces: list[str] = []
    cursor = 0
    while cursor < len(text):
        end = min(len(text), cursor + max_chars)
        if end < len(text):
            search_start = cursor + max_chars // 2
            candidates = [text.rfind(mark, search_start, end) for mark in ("。", "！", "？", "；", "\n", "，", ",")]
            boundary = max(candidates)
            if boundary > cursor:
                end = boundary + 1
        pieces.append(text[cursor:end].strip())
        cursor = end
    return [piece for piece in pieces if piece]


def _sentences(text: str, max_chars: int) -> list[str]:
    rough = [part.strip() for part in SENTENCE_BOUNDARY.split(text) if part.strip()]
    output: list[str] = []
    for part in rough:
        output.extend(_split_long_piece(part, max_chars))
    return output


def chunk_sections(sections: list[ParsedSection], target_size: int = 900, overlap: int = 120) -> list[TextChunk]:
    if not sections:
        return []
    target_size = max(300, target_size)
    overlap = min(max(0, overlap), target_size // 3)
    chunks: list[TextChunk] = []

    for section in sections:
        prefix = f"{section.heading}\n" if section.heading else ""
        max_body = max(200, target_size - len(prefix))
        sentences = _sentences(section.text, max_body)
        if not sentences:
            continue
        body = ""
        for sentence in sentences:
            separator = "" if not body or body.endswith("\n") else ""
            candidate = body + separator + sentence
            if body and len(prefix) + len(candidate) > target_size:
                content = (prefix + body).strip()
                chunks.append(
                    TextChunk(
                        index=len(chunks),
                        content=content,
                        heading=section.heading,
                        page_start=section.page,
                        page_end=section.page,
                        char_count=len(content),
                    )
                )
                body = body[-overlap:] + sentence if overlap else sentence
            else:
                body = candidate
        if body.strip():
            content = (prefix + body).strip()
            if chunks and len(content) < 120 and chunks[-1].heading == section.heading and chunks[-1].page_end == section.page:
                previous = chunks[-1]
                joined = (previous.content + content[len(prefix):]).strip()
                chunks[-1] = TextChunk(
                    index=previous.index,
                    content=joined,
                    heading=previous.heading,
                    page_start=previous.page_start,
                    page_end=section.page,
                    char_count=len(joined),
                )
            else:
                chunks.append(
                    TextChunk(
                        index=len(chunks),
                        content=content,
                        heading=section.heading,
                        page_start=section.page,
                        page_end=section.page,
                        char_count=len(content),
                    )
                )
    return chunks
