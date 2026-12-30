# Existing Upstream Architecture (OpenKB & PageIndex)

This document summarizes the verified architecture of **OpenKB** (`ff54396`) and **PageIndex** (`75804be`) based on direct source inspection.

## OpenKB Architecture

```mermaid
flowchart TD
    Raw["Raw Inputs (PDF, DOCX, MD, PPTX, XLSX, CSV, TXT, URL)"] --> Add["add_coordinator.py"]
    Add --> Short{"PDF >= 20 pages?"}
    Short -->|No| MD["converter.py (markitdown -> wiki/sources/*.md)"]
    Short -->|Yes| PI["indexer.py (PageIndexClient -> tree + wiki/sources/*.json)"]
    MD --> Comp["agent/compiler.py (LiteLLM prompt-cached compilation)"]
    PI --> Comp
    Comp --> Wiki["wiki/ Vault: summaries/, concepts/, entities/, index.md, log.md"]
    Wiki --> Lint["lint.py (wikilink & frontmatter checks)"]
    Wiki --> Query["agent/query.py (OpenAI Agents SDK, 3 tools)"]
    Wiki --> Chat["agent/chat.py (session + write_file + skills)"]
    Wiki --> API["api.py (FastAPI + optional bearer token + SSE)"]
    Wiki --> Viz["visualize.py (HTML graph export)"]
```

### Storage Layout (OpenKB)
- `.openkb/config.yaml`: `model`, `language`, `pageindex_threshold`, `entity_types`, `concurrency`.
- `.openkb/registry.json`: SHA-256 `HashRegistry` mapping file digest → metadata (`doc_name`, `path`, `raw_path`, `source_path`).
- `wiki/sources/`: extracted short-doc Markdown or long-doc per-page JSON.
- `wiki/summaries/`: one OKF YAML-frontmatter Markdown page per source (`type: "Summary"`).
- `wiki/concepts/`: cross-document recurring themes (`type: "Concept"`).
- `wiki/entities/`: named proper nouns with configurable `type:` (`person`, `organization`, `place`, `product`, `work`, `event`, `other`).
- `wiki/explorations/`: saved query answers and analyses.
- `wiki/index.md` & `wiki/log.md` & `wiki/AGENTS.md`: catalog, append-only operation log, and schema instructions.

### Key Concurrency & Runtime Pattern
- `kb_ingest_lock` uses `threading.local` reentrancy; `api.py` wraps async mutation routes in a per-KB `asyncio.Lock` because FastAPI executes coroutines on a single thread.
- Single-node filesystem design — no relational database, no multi-tenant partitioning, no distributed queue.

## PageIndex Architecture

```mermaid
flowchart LR
    PDF["PDF / BytesIO"] --> Mode{"Mode"}
    Mode -->|Classic| Classic["page_index_classic.py (LLM TOC extraction)"]
    Mode -->|Flash| Flash["flash/ (pdfium layout stats + bookmarks + heading cliques)"]
    MD["Markdown"] --> PIMd["page_index_md.py (heading parser + token thinning)"]
    Classic --> Store["local_store.py DocStore (tree.json, pages.json, doc.json, manifest.json)"]
    Flash --> Store
    PIMd --> Store
    Store --> Search["page_search.py / local_chat.py / agent_tools.py"]
```

### Key Tree Contract
Each tree JSON contains:
- `doc_name`: original document name
- `doc_description` (optional) / `doc_title` (Flash)
- `toc_source` (Flash): `detected | bookmarks | hybrid | pages | unreadable`
- `structure`: recursive list of `{title, node_id, start_index, end_index, summary?, text?, key_items?, nodes?}`

### Strengths Carried Forward
- Hierarchical vectorless tree indexing avoids fixed-size chunk boundaries breaking section context on long regulatory PDFs.
- Lossless YAML frontmatter parsing (`\n---` anchor) avoids corrupting pages with embedded `---`.
- Wikilink normalization and ghost-link stripping keep compiled wikis consistent.
- Atomic JSON writes (`tmp` + `fsync` + `os.replace`) and `_is_safe_id()` guard against path traversal and partial writes.
