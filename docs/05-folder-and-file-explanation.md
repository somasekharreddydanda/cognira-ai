# 05 — Folder and File Explanation

```text
cognira-ai/
├── backend/                # FastAPI server, config, SQLAlchemy DB, security, observability, ingestion
│   ├── db/                 # models.py (14 tables), session.py (WAL), alembic/ migrations
│   ├── ingestion/          # parser.py, chunker.py, pipeline.py
│   ├── observability/      # metrics.py (Prometheus), tracing.py (OTel ring buffer)
│   ├── security/           # auth.py, rbac.py, pii.py, injection.py, rate_limit.py, cache.py, audit.py
│   ├── config.py           # Pydantic BaseSettings
│   ├── llm.py              # Honest external/deterministic LLM provider
│   └── main.py             # REST + SSE API + SPA static mount
├── agents/                 # LangGraph state.py and 8-node workflow.py
├── retrieval/              # Pure-NumPy SVD + BM25 + Hybrid RRF + adaptive router + metrics.py
├── knowledge/              # openkb_adapter.py, pageindex_adapter.py, graph_store.py, intelligence.py
├── mcp_server/             # Named mcp_server (NOT mcp/) to avoid shadowing PyPI mcp v2 SDK!
├── evaluation/             # harness.py (6-strategy runner) + gate.py (exit 0/1/2)
├── datasets/               # generate_bfsi_corpus.py, bfsi_corpus/ (110 docs), eval_questions.json (220 Qs)
├── benchmarks/             # Measured benchmark_results.json, raw CSV, optimization JSON, SVG chart
├── frontend/               # Zero-build ES2022 SPA (index.html, styles.css, api.js, charts.js, app.js)
├── infrastructure/         # Dockerfile, aws/main.tf, aws/architecture.md, backup_recovery.md
├── scripts/                # setup.ps1, start.ps1, run_tests.ps1, seed_and_benchmark.py
├── tests/                  # 15 pytest tests across security, retrieval, ingestion, PDF/DOCX, agents, MCP
├── docs/                   # Phase 1 upstream audit + docs/01..22 learning guides
└── .github/workflows/ci.yml
```

## Why Is `mcp_server/` Not Named `mcp/`?
Because Python searches the working directory before `site-packages`. Naming a folder `mcp/` would shadow the official `mcp` PyPI package (`from mcp.server.mcpserver import MCPServer`) and break imports!
