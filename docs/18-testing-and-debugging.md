# 18 — Testing and Debugging

## Test Suite (`tests/`)
- `test_security_and_rbac.py` — PBKDF2, JWT round-trip, PII redaction, injection blocking, workspace isolation, ACL-filtered wiki leakage prevention, cache isolation, API 401/403 enforcement.
- `test_retrieval_and_metrics.py` — True multi-doc `Recall@K` vs `Hit Rate@K`, duplicate-ID inflation guard, adaptive router branches, EvalGate exit codes (`0/1`).
- `test_ingestion_wiki_graph.py` — OpenKB frontmatter/wikilinks, PageIndex tree search, CSV tables, SHA-256 dedup, versioning (`v1 -> v2`), contradiction detection, GraphRAG multi-hop, secure delete cleanup.
- `test_agents_mcp_api.py` — Full REST E2E journey, cache hit, SSE streaming, prompt-injection block, HITL approve + `409` duplicate decision guard, forbidden cross-role comparison (`403`), all **8 MCP tools**, audit log, SPA load.
- `test_pdf_docx_load_and_errors.py` — Real PyMuPDF PDF with bookmarks, DOCX table extraction, HTML table extraction, unsupported `.exe` & empty-file rejection, upstream PageIndex schema compatibility, 24-request concurrent load sanity.

## Debugging Common Issues on Windows
- **`pytest` `WinError 5` temp permission error:** Pass `--basetemp=<dir>` and `-o cache_dir=<dir>`.
- **`sklearn` DLL blocked by Application Control:** Resolved permanently by switching `retrieval/engine.py` to pure NumPy (`_LocalTfidfSVD`).
- **Port 8080 busy:** Run `uvicorn backend.main:app --port 8081` and update `COGNIRA_CORS_ORIGINS`.
