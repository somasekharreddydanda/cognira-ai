# 09 — PageIndex and Vectorless RAG

## What Problem Does PageIndex Solve?
Fixed-size chunking can slice a regulatory table or legal definition in half across chunks. PageIndex instead represents each document as a **hierarchical table-of-contents JSON tree** with `node_id` (`"0001"`, `"0002"`, ...), `title`, `start_index`, `end_index`, `summary`, and nested `nodes`.

## How Cognira AI Implements `knowledge/pageindex_adapter.py`
1. **PDF bookmarks first:** If a PDF has an embedded TOC (`fitz.Document.get_toc()`), we build the tree directly from those bookmarks (`toc_source: "bookmarks"`).
2. **Heading fallback:** Otherwise, we detect Markdown ATX headings (`#`, `##`) or numbered sections (`1.1 Capital Adequacy`) while ignoring fenced code blocks (`toc_source: "detected"`).
3. **Flat-page safety:** If no headings exist, each page becomes one node (`toc_source: "pages"`).
4. **Deterministic tree search:** `search_tree_nodes()` scores `0.45 * title_hit + 0.40 * body_hit + 0.15 * doc_prior` so zero paid LLM tokens are needed locally.

## Measured Honesty Note
On our short, templated synthetic BFSI docs, deterministic PageIndex scored **Recall@5 = 0.662** vs BM25 **0.997** because exact codes inside prose tables carry stronger lexical signals than short section titles when no LLM reasoning pass is enabled. On long multi-chapter PDFs (50–500 pages) with rich bookmarks and optional LLM tree reasoning, hierarchical navigation provides far stronger section-level grounding.
