# Third-Party Notices

Cognira AI is an original application that references schemas, design patterns, and public sample structures from open-source projects. It does **not** redistribute upstream source trees.

## Referenced Upstream Projects

### 1. VectifyAI / OpenKB
- **URL:** https://github.com/VectifyAI/OpenKB
- **Inspected Commit:** `ff54396e575ee6feb0113b631a34caa082b441cc` (2026-07-22)
- **License:** Apache License, Version 2.0
- **Copyright:** `Copyright 2026 Vectify AI`
- **How Referenced:** Cognira AI's `knowledge/openkb_adapter.py` implements clean, permission-aware adapters compatible with OpenKB's Google Open Knowledge Format (OKF) wiki directory contract (`summaries/`, `concepts/`, `entities/`, `sources/`, `index.md`, `log.md`, `AGENTS.md`), `[[wikilink]]` normalization rules, and line-anchored YAML frontmatter format. No upstream OpenKB source files are copied or redistributed inside this repository.

### 2. VectifyAI / PageIndex
- **URL:** https://github.com/VectifyAI/PageIndex
- **Inspected Commit:** `75804be856f44098d955f677d2b6ac83e8a5a4dd` (2026-12-17)
- **License:** MIT License
- **Copyright:** `Copyright (c) 2025 Vectify AI`
- **How Referenced:** Cognira AI's `knowledge/pageindex_adapter.py` outputs PageIndex-compatible hierarchical JSON trees (`doc_name`, `doc_description`, `toc_source`, recursive `structure` with 4-digit `node_id`, `start_index`, `end_index`, `summary`, `nodes`) using zero-LLM PyMuPDF/Markdown parsing locally, with optional hook support when `pageindex` is installed in an isolated environment. No upstream PageIndex source files are copied or redistributed inside this repository.

### 3. Additional Architectural Inspirations (Design Concepts Only)
- **Langfuse** (https://github.com/langfuse/langfuse, MIT) — Optional trace-export adapter hook pattern in `backend/observability/`.
- **rahulnyk/knowledge_graph** (https://github.com/rahulnyk/knowledge_graph, MIT) — Conceptual inspiration for entity/relationship extraction and graph visualization.
- **evalgate-llm** (https://github.com/somasekharreddydanda/evalgate-llm) — Regression quality-gate exit code convention (`0` pass, `1` threshold fail, `2` config/execution error).

## Runtime Python Libraries
Cognira AI relies on standard open-source Python packages installed via `pip` (see `requirements.txt` / `pyproject.toml`), including FastAPI, Uvicorn, Pydantic, SQLAlchemy, Alembic, aiosqlite, LangGraph, LangChain Core, Model Context Protocol (`mcp`), rank-bm25, NetworkX, NumPy, SciPy, scikit-learn, pandas, PyMuPDF, pypdf, python-docx, BeautifulSoup4, lxml, openpyxl, PyYAML, cryptography, OpenTelemetry SDK, prometheus-client, httpx, and pytest. Each remains governed by its respective license.
