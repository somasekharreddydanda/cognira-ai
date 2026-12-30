"""Structure-aware chunking preserving section titles, page numbers, and overlap."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Any

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+)$")


@dataclass
class ChunkDraft:
    chunk_index: int
    section_title: str
    page_number: int
    content: str
    token_count: int
    content_hash: str


def _est_tokens(text: str) -> int:
    return max(1, int(round(len(text.split()) * 1.32)))


def chunk_pages(
    pages: list[dict[str, Any]],
    *,
    chunk_size: int = 700,
    chunk_overlap: int = 120,
) -> list[ChunkDraft]:
    chunks: list[ChunkDraft] = []
    current_section = "Overview"
    idx = 0

    for page in pages:
        pno = int(page.get("page_number", 1))
        raw = str(page.get("text", "")).strip()
        if not raw:
            continue
        paragraphs = [p.strip() for p in re.split(r"\n{2,}", raw) if p.strip()]
        buf = ""

        def _emit(text: str, sec: str) -> None:
            nonlocal idx
            cleaned = text.strip()
            if not cleaned:
                return
            chunks.append(ChunkDraft(
                chunk_index=idx,
                section_title=sec[:220],
                page_number=pno,
                content=cleaned,
                token_count=_est_tokens(cleaned),
                content_hash=hashlib.sha256(cleaned.encode("utf-8")).hexdigest(),
            ))
            idx += 1

        for para in paragraphs:
            first_line = para.splitlines()[0].strip()
            hm = _HEADING_RE.match(first_line)
            if hm:
                if buf.strip():
                    _emit(buf, current_section)
                    buf = ""
                current_section = hm.group(2).strip()
            if len(buf) + len(para) + 2 <= chunk_size:
                buf = f"{buf}\n\n{para}".strip() if buf else para
            else:
                if buf.strip():
                    _emit(buf, current_section)
                    tail = buf[-chunk_overlap:] if chunk_overlap > 0 and len(buf) > chunk_overlap else ""
                    buf = f"{tail}\n\n{para}".strip() if tail else para
                else:
                    # Oversized single paragraph — hard window with overlap.
                    start = 0
                    step = max(120, chunk_size - chunk_overlap)
                    while start < len(para):
                        _emit(para[start : start + chunk_size], current_section)
                        start += step
                    buf = ""
        if buf.strip():
            _emit(buf, current_section)
    return chunks
