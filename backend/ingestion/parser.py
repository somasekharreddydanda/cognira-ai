"""Multi-format document parser with table extraction and optional OCR availability notice."""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup

SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".txt", ".md", ".csv", ".html", ".htm"}


@dataclass
class ParsedTable:
    page_number: int
    caption: str
    headers: list[str]
    rows: list[list[str]]
    markdown_text: str


@dataclass
class ParsedDocument:
    pages: list[dict[str, Any]]
    full_text: str
    tables: list[ParsedTable] = field(default_factory=list)
    page_count: int = 1
    ocr_used: bool = False
    warnings: list[str] = field(default_factory=list)


def _table_to_markdown(headers: list[str], rows: list[list[str]]) -> str:
    if not headers and not rows:
        return ""
    cols = headers if headers else [f"Col {i+1}" for i in range(len(rows[0]))]
    lines = ["| " + " | ".join(cols) + " |", "| " + " | ".join("---" for _ in cols) + " |"]
    for row in rows[:40]:
        padded = row + [""] * max(0, len(cols) - len(row))
        lines.append("| " + " | ".join(str(c).replace("|", "\\|").replace("\n", " ") for c in padded[: len(cols)]) + " |")
    return "\n".join(lines)


def parse_file(path: Path) -> ParsedDocument:
    ext = path.suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise ValueError(f"Unsupported file extension: {ext}. Allowed: {sorted(SUPPORTED_EXTENSIONS)}")
    if ext == ".pdf":
        return _parse_pdf(path)
    if ext == ".docx":
        return _parse_docx(path)
    if ext == ".csv":
        return _parse_csv(path)
    if ext in {".html", ".htm"}:
        return _parse_html(path)
    return _parse_text_or_md(path)


def parse_bytes(filename: str, content: bytes) -> ParsedDocument:
    ext = Path(filename).suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise ValueError(f"Unsupported file extension: {ext}.")
    if ext in {".txt", ".md"}:
        text = content.decode("utf-8", errors="replace")
        return _split_markdown_pages(text)
    if ext == ".csv":
        return _parse_csv_text(content.decode("utf-8", errors="replace"))
    if ext in {".html", ".htm"}:
        return _parse_html_text(content.decode("utf-8", errors="replace"))
    raise ValueError("Binary formats (.pdf/.docx) must be parsed from a saved file path.")


def _parse_pdf(path: Path) -> ParsedDocument:
    import fitz  # PyMuPDF

    doc = fitz.open(str(path))
    pages: list[dict[str, Any]] = []
    tables: list[ParsedTable] = []
    warnings: list[str] = []
    empty_pages = 0

    for idx in range(doc.page_count):
        page = doc.load_page(idx)
        text = (page.get_text("text") or "").strip()
        if not text:
            empty_pages += 1
        pages.append({"page_number": idx + 1, "text": text})
        try:
            found_tables = page.find_tables()
            for t_idx, tbl in enumerate(found_tables.tables if found_tables else []):
                extracted = tbl.extract() or []
                if len(extracted) >= 2:
                    headers = [str(c or "").strip() for c in extracted[0]]
                    rows = [[str(c or "").strip() for c in row] for row in extracted[1:]]
                    tables.append(ParsedTable(
                        page_number=idx + 1,
                        caption=f"Table {t_idx + 1} (Page {idx + 1})",
                        headers=headers,
                        rows=rows,
                        markdown_text=_table_to_markdown(headers, rows),
                    ))
        except Exception:
            pass

    page_count = doc.page_count or 1
    doc.close()
    if empty_pages > 0:
        warnings.append(
            f"{empty_pages} page(s) contained no embedded text; local OCR (Tesseract) is not configured in this environment."
        )
    full_text = "\n\n".join(p["text"] for p in pages if p["text"]).strip()
    return ParsedDocument(
        pages=pages,
        full_text=full_text,
        tables=tables,
        page_count=page_count,
        ocr_used=False,
        warnings=warnings,
    )


def _parse_docx(path: Path) -> ParsedDocument:
    import docx

    d = docx.Document(str(path))
    paras: list[str] = []
    for p in d.paragraphs:
        txt = p.text.strip()
        if not txt:
            continue
        style = (p.style.name if p.style else "").lower()
        if "heading 1" in style:
            paras.append(f"# {txt}")
        elif "heading 2" in style:
            paras.append(f"## {txt}")
        elif "heading 3" in style:
            paras.append(f"### {txt}")
        else:
            paras.append(txt)

    tables: list[ParsedTable] = []
    for t_idx, tbl in enumerate(d.tables):
        raw_rows = [[cell.text.strip() for cell in row.cells] for row in tbl.rows]
        if len(raw_rows) >= 2:
            headers, rows = raw_rows[0], raw_rows[1:]
            md = _table_to_markdown(headers, rows)
            tables.append(ParsedTable(
                page_number=1,
                caption=f"DOCX Table {t_idx + 1}",
                headers=headers,
                rows=rows,
                markdown_text=md,
            ))
            paras.append(md)

    text = "\n\n".join(paras)
    return ParsedDocument(
        pages=[{"page_number": 1, "text": text}],
        full_text=text,
        tables=tables,
        page_count=max(1, len(text) // 3200 + 1),
    )


def _parse_csv(path: Path) -> ParsedDocument:
    return _parse_csv_text(path.read_text(encoding="utf-8", errors="replace"))


def _parse_csv_text(raw: str) -> ParsedDocument:
    reader = list(csv.reader(io.StringIO(raw)))
    if not reader:
        return ParsedDocument(pages=[{"page_number": 1, "text": ""}], full_text="", page_count=1)
    headers = [c.strip() for c in reader[0]]
    rows = [[c.strip() for c in r] for r in reader[1:] if any(x.strip() for x in r)]
    md = _table_to_markdown(headers, rows)
    narrative_lines = [
        ", ".join(f"{h}: {val}" for h, val in zip(headers, row))
        for row in rows[:200]
    ]
    full_text = f"# Tabular Data\n\n{md}\n\n" + "\n".join(narrative_lines)
    tbl = ParsedTable(page_number=1, caption="CSV Dataset", headers=headers, rows=rows[:200], markdown_text=md)
    return ParsedDocument(
        pages=[{"page_number": 1, "text": full_text}],
        full_text=full_text,
        tables=[tbl],
        page_count=1,
    )


def _parse_html(path: Path) -> ParsedDocument:
    return _parse_html_text(path.read_text(encoding="utf-8", errors="replace"))


def _parse_html_text(raw: str) -> ParsedDocument:
    soup = BeautifulSoup(raw, "lxml")
    for bad in soup(["script", "style", "noscript"]):
        bad.decompose()
    tables: list[ParsedTable] = []
    for t_idx, tbl in enumerate(soup.find_all("table")):
        tr_rows = []
        for tr in tbl.find_all("tr"):
            cells = [c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"])]
            if cells:
                tr_rows.append(cells)
        if len(tr_rows) >= 2:
            md = _table_to_markdown(tr_rows[0], tr_rows[1:])
            tables.append(ParsedTable(page_number=1, caption=f"HTML Table {t_idx + 1}", headers=tr_rows[0], rows=tr_rows[1:], markdown_text=md))
    text = soup.get_text("\n", strip=True)
    if tables:
        text += "\n\n" + "\n\n".join(t.markdown_text for t in tables)
    return ParsedDocument(pages=[{"page_number": 1, "text": text}], full_text=text, tables=tables, page_count=1)


def _parse_text_or_md(path: Path) -> ParsedDocument:
    return _split_markdown_pages(path.read_text(encoding="utf-8", errors="replace"))


def _split_markdown_pages(text: str) -> ParsedDocument:
    # Support explicit form-feed page breaks or synthetic ``<!-- page:N -->`` markers.
    parts = re.split(r"\f|<!--\s*page:\s*\d+\s*-->", text)
    pages: list[dict[str, Any]] = []
    for idx, part in enumerate(parts, start=1):
        cleaned = part.strip()
        if cleaned:
            pages.append({"page_number": idx, "text": cleaned})
    if not pages:
        pages = [{"page_number": 1, "text": text.strip()}]

    tables: list[ParsedTable] = []
    for p in pages:
        tbl_lines: list[str] = []
        for line in p["text"].splitlines():
            if line.strip().startswith("|") and line.strip().endswith("|"):
                tbl_lines.append(line.strip())
            else:
                if len(tbl_lines) >= 3:
                    headers = [c.strip() for c in tbl_lines[0].strip("|").split("|")]
                    rows = [
                        [c.strip() for c in r.strip("|").split("|")]
                        for r in tbl_lines[2:]
                        if not re.match(r"^[\|\-\s:]+$", r)
                    ]
                    if rows:
                        tables.append(ParsedTable(
                            page_number=p["page_number"],
                            caption=f"Markdown Table (Page {p['page_number']})",
                            headers=headers,
                            rows=rows,
                            markdown_text="\n".join(tbl_lines),
                        ))
                tbl_lines = []
        if len(tbl_lines) >= 3:
            headers = [c.strip() for c in tbl_lines[0].strip("|").split("|")]
            rows = [
                [c.strip() for c in r.strip("|").split("|")]
                for r in tbl_lines[2:]
                if not re.match(r"^[\|\-\s:]+$", r)
            ]
            if rows:
                tables.append(ParsedTable(
                    page_number=p["page_number"],
                    caption=f"Markdown Table (Page {p['page_number']})",
                    headers=headers,
                    rows=rows,
                    markdown_text="\n".join(tbl_lines),
                ))

    return ParsedDocument(
        pages=pages,
        full_text="\n\n".join(p["text"] for p in pages),
        tables=tables,
        page_count=len(pages),
    )
