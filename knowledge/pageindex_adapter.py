"""PageIndex-compatible hierarchical tree builder and vectorless retriever.

Attributed design contract: VectifyAI/PageIndex (MIT, commit 75804be856f44098d955f677d2b6ac83e8a5a4dd).
This adapter outputs trees matching PageIndex's ``{doc_name, doc_description, toc_source, structure}``
schema without requiring paid API calls or conflicting upstream dependency pins.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

_MD_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+)$")
_NUM_HEADING_RE = re.compile(r"^(\d+(?:\.\d+){0,3})[\s.)\-]+([A-Z][^\n]{2,110})$")
_STOPWORDS = frozenset({
    "the", "and", "for", "with", "that", "this", "from", "are", "was", "were",
    "have", "has", "had", "not", "but", "into", "under", "over", "what", "which",
    "when", "where", "how", "does", "all", "any", "can", "may", "shall", "must",
})


def _make_summary(text: str, max_chars: int = 260) -> str:
    cleaned = re.sub(r"\s+", " ", text).strip()
    if len(cleaned) <= max_chars:
        return cleaned
    cut = cleaned.rfind(". ", 0, max_chars)
    if cut > 80:
        return cleaned[: cut + 1]
    return cleaned[:max_chars].rstrip() + "..."


def _tokenize(text: str) -> set[str]:
    return {
        tok for tok in re.findall(r"[a-z0-9]{2,}", text.lower())
        if tok not in _STOPWORDS
    }


def _assign_node_ids(nodes: list[dict[str, Any]], counter: list[int] | None = None) -> None:
    if counter is None:
        counter = [1]
    for node in nodes:
        node["node_id"] = f"{counter[0]:04d}"
        counter[0] += 1
        children = node.get("nodes") or []
        if children:
            _assign_node_ids(children, counter)


def build_tree_from_pages(
    doc_name: str,
    pages: list[dict[str, Any]],
    *,
    doc_description: str = "",
    pdf_path: Path | None = None,
) -> dict[str, Any]:
    """Build a PageIndex-compatible JSON tree from parsed pages (and optional PDF bookmarks)."""
    toc_source = "detected"
    if pdf_path is not None and pdf_path.suffix.lower() == ".pdf" and pdf_path.exists():
        bookmark_tree = _extract_pdf_bookmark_tree(pdf_path, pages)
        if bookmark_tree:
            toc_source = "bookmarks"
            _assign_node_ids(bookmark_tree)
            return {
                "doc_name": doc_name,
                "doc_description": doc_description or _make_summary(pages[0]["text"] if pages else ""),
                "toc_source": toc_source,
                "structure": bookmark_tree,
            }

    stack: list[tuple[int, dict[str, Any]]] = []
    roots: list[dict[str, Any]] = []
    in_code_block = False

    for page in pages:
        pno = int(page.get("page_number", 1))
        text = str(page.get("text", ""))
        lines = text.splitlines()
        buffer: list[str] = []

        def _flush_buffer() -> None:
            if not buffer:
                return
            snippet = "\n".join(buffer).strip()
            buffer.clear()
            if not snippet:
                return
            if stack:
                target = stack[-1][1]
                target["text"] = (target.get("text", "") + "\n" + snippet).strip()
                target["end_index"] = max(target["end_index"], pno)
            else:
                node = {
                    "title": f"Page {pno}",
                    "start_index": pno,
                    "end_index": pno,
                    "text": snippet,
                    "nodes": [],
                }
                roots.append(node)
                stack.append((1, node))

        for raw_line in lines:
            stripped = raw_line.strip()
            if stripped.startswith("```"):
                in_code_block = not in_code_block
                buffer.append(raw_line)
                continue
            if not in_code_block:
                md_m = _MD_HEADING_RE.match(stripped)
                num_m = None if md_m else _NUM_HEADING_RE.match(stripped)
                if md_m:
                    _flush_buffer()
                    level = len(md_m.group(1))
                    title = md_m.group(2).strip()
                    node = {
                        "title": title[:160],
                        "start_index": pno,
                        "end_index": pno,
                        "text": "",
                        "nodes": [],
                    }
                    while stack and stack[-1][0] >= level:
                        stack.pop()
                    if stack:
                        stack[-1][1]["nodes"].append(node)
                    else:
                        roots.append(node)
                    stack.append((level, node))
                    continue
                if num_m and len(stripped) <= 115 and not stripped.endswith("."):
                    _flush_buffer()
                    level = min(4, num_m.group(1).count(".") + 1)
                    title = f"{num_m.group(1)} {num_m.group(2).strip()}"
                    node = {
                        "title": title[:160],
                        "start_index": pno,
                        "end_index": pno,
                        "text": "",
                        "nodes": [],
                    }
                    while stack and stack[-1][0] >= level:
                        stack.pop()
                    if stack:
                        stack[-1][1]["nodes"].append(node)
                    else:
                        roots.append(node)
                    stack.append((level, node))
                    continue
            buffer.append(raw_line)
        _flush_buffer()

    if not roots:
        toc_source = "pages" if pages else "unreadable"
        for page in pages:
            pno = int(page.get("page_number", 1))
            text = str(page.get("text", "")).strip()
            roots.append({
                "title": f"Page {pno}",
                "start_index": pno,
                "end_index": pno,
                "text": text,
                "nodes": [],
            })

    def _finalize(node: dict[str, Any]) -> None:
        children = node.get("nodes") or []
        for child in children:
            _finalize(child)
            node["end_index"] = max(node["end_index"], child["end_index"])
        node["summary"] = _make_summary(node.get("text") or node["title"])
        if not children:
            node.pop("nodes", None)

    for root in roots:
        _finalize(root)
    _assign_node_ids(roots)

    return {
        "doc_name": doc_name,
        "doc_description": doc_description or (roots[0].get("summary", "") if roots else ""),
        "toc_source": toc_source,
        "structure": roots,
    }


def _extract_pdf_bookmark_tree(pdf_path: Path, pages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    try:
        import fitz  # PyMuPDF
    except ImportError:
        return []
    try:
        doc = fitz.open(str(pdf_path))
        toc = doc.get_toc()
        page_count = doc.page_count
        doc.close()
    except Exception:
        return []
    if not toc:
        return []

    page_map = {int(p["page_number"]): str(p.get("text", "")) for p in pages}
    flat: list[tuple[int, dict[str, Any]]] = []
    for idx, entry in enumerate(toc):
        level, title, start_page = int(entry[0]), str(entry[1]).strip(), max(1, int(entry[2]))
        next_start = page_count + 1
        if idx + 1 < len(toc):
            next_start = max(start_page, int(toc[idx + 1][2]))
        end_page = max(start_page, min(page_count, next_start - 1 if next_start > start_page else start_page))
        text = "\n".join(page_map.get(p, "") for p in range(start_page, end_page + 1))
        flat.append((
            level,
            {
                "title": title[:160],
                "start_index": start_page,
                "end_index": end_page,
                "summary": _make_summary(text or title),
                "text": text[:2400],
                "nodes": [],
            },
        ))

    roots: list[dict[str, Any]] = []
    stack: list[tuple[int, dict[str, Any]]] = []
    for level, node in flat:
        while stack and stack[-1][0] >= level:
            stack.pop()
        if stack:
            stack[-1][1]["nodes"].append(node)
        else:
            roots.append(node)
        stack.append((level, node))
    return roots


def flatten_tree_nodes(tree: dict[str, Any], path_prefix: str = "") -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []

    def _walk(nodes: list[dict[str, Any]], ancestors: list[str]) -> None:
        for node in nodes:
            title = str(node.get("title", "Section"))
            current_path = ancestors + [title]
            out.append({
                "node_id": str(node.get("node_id", "")),
                "title": title,
                "path": " > ".join(current_path),
                "start_index": int(node.get("start_index", 1)),
                "end_index": int(node.get("end_index", node.get("start_index", 1))),
                "summary": str(node.get("summary", "")),
                "text": str(node.get("text", "")),
            })
            if node.get("nodes"):
                _walk(node["nodes"], current_path)

    _walk(tree.get("structure") or [], [path_prefix] if path_prefix else [])
    return out


def search_tree_nodes(
    doc_trees: list[dict[str, Any]],
    query: str,
    *,
    top_k: int = 6,
) -> list[dict[str, Any]]:
    """Deterministic reasoning-inspired tree search over hierarchical PageIndex trees.

    Scores branch titles, breadcrumb paths, summaries, and section texts so long
    documents are navigated structurally instead of via blind fixed-window chunks.
    """
    q_tokens = _tokenize(query)
    if not q_tokens:
        return []
    scored: list[dict[str, Any]] = []
    for entry in doc_trees:
        doc_id = str(entry["document_id"])
        doc_title = str(entry.get("title", doc_id))
        tree = entry.get("tree") or {}
        if not tree.get("structure"):
            continue
        doc_desc_tokens = _tokenize(str(tree.get("doc_description", "")) + " " + doc_title)
        doc_prior = len(q_tokens & doc_desc_tokens) / max(1, len(q_tokens))
        for node in flatten_tree_nodes(tree, path_prefix=doc_title):
            title_toks = _tokenize(node["title"] + " " + node["path"])
            body_toks = _tokenize(node["summary"] + " " + node["text"])
            title_hit = len(q_tokens & title_toks) / max(1, len(q_tokens))
            body_hit = len(q_tokens & body_toks) / max(1, len(q_tokens))
            score = round(0.45 * title_hit + 0.40 * body_hit + 0.15 * doc_prior, 5)
            if score <= 0.0:
                continue
            content = (node["text"] or node["summary"]).strip()
            if not content:
                continue
            scored.append({
                "document_id": doc_id,
                "document_title": doc_title,
                "node_id": node["node_id"],
                "section_title": node["path"],
                "page_number": node["start_index"],
                "end_page": node["end_index"],
                "content": content[:1400],
                "score": score,
                "strategy": "pageindex",
            })
    scored.sort(key=lambda item: item["score"], reverse=True)
    return scored[:top_k]
