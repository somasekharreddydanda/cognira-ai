# Cognira AI — Enterprise Agentic Knowledge Intelligence Platform

Cognira AI is an independent, modular-monolith AI engineering platform for **financial services, banking, insurance, and payment operations (BFSI)**. It combines multi-format document ingestion, **six ACL-enforced retrieval strategies**, OpenKB-compatible compiled wiki storage, PageIndex-compatible hierarchical tree indexing, GraphRAG multi-hop reasoning, an 8-node **LangGraph** workflow, an RBAC-enforced **MCP v2** server, a **13-page zero-build web application**, and a reproducible **110-document / 220-question** benchmark suite.

> **Honesty & Runtime Disclosure:** Local mode defaults to zero-cost **`deterministic_local`** extractive synthesis and pure-NumPy TF-IDF + SVD embeddings (zero paid API keys required, zero fabricated LLM outputs). Optional external OpenAI-compatible LLM, Neo4j, Redis, PostgreSQL + `pgvector`, and Langfuse hooks are documented and configurable via `.env`. All corpus documents are **100% synthetic** educational BFSI artifacts.

## Architecture

```mermaid
flowchart TB
    UI["Web App (frontend/ — 13 Pages, ES2022 SPA)"] -->|REST + SSE + JWT| API["FastAPI Backend (backend/main.py)"]
    MCPClient["MCP Client / Agent"] -->|MCP SDK v2| MCP["MCP Server (mcp_server/server.py — 8 Tools)"]

    API --> Sec["Auth / RBAC / ACL / PII / Injection / Rate Limit / Cache"]
    MCP --> Sec

    Sec --> Ing["Ingestion Pipeline (PDF, DOCX, TXT, MD, CSV, HTML)"]
    Sec --> Agents["LangGraph Workflow (8 Nodes + SqliteSaver)"]
    Sec --> Intel["Document Intelligence (Diff, Contradictions, Freshness)"]

    Ing --> DB["SQLite WAL (14+ Tables, Alembic)"]
    Ing --> PI["PageIndex Adapter (Hierarchical JSON Trees)"]
    Ing --> OKB["OpenKB Adapter (ACL-Scoped OKF Wiki)"]
    Ing --> KG["Graph Store (NetworkX + SQLite / Neo4j Cypher Preview)"]

    Agents --> Ret["Retrieval Engine (BM25, SVD Vector, Hybrid RRF, PageIndex, GraphRAG, Adaptive)"]
    Ret --> DB
    Ret --> PI
    Ret --> KG

    API --> Obs["Observability (/metrics Prometheus + OTel Spans + Audit Log)"]
```

## Key Features & Original Contributions

- **Permission-Safe OpenKB Wiki (`knowledge/openkb_adapter.py`):** Compiles OKF-compatible Markdown (`summaries/`, `concepts/`, `entities/`, `index.md`, `log.md`, `AGENTS.md`) with lossless YAML frontmatter and wikilink hygiene — **closing upstream OpenKB's global cross-doc leak gap** by tagging every page with `source_doc_ids` and dynamically filtering unauthorized backlinks per caller.
- **PageIndex-Compatible Tree Indexing (`knowledge/pageindex_adapter.py`):** Builds hierarchical JSON trees from PDF bookmarks or Markdown/numbered headings with deterministic tree search (`toc_source: bookmarks | detected | pages`).
- **Six Retrieval Strategies (`retrieval/engine.py`):** `bm25`, `vector` (pure-NumPy `_LocalTfidfSVD`), `hybrid` (concurrent BM25 + vector + RRF + cross-score reranker), `pageindex`, `graphrag` (NetworkX multi-hop BFS), and `adaptive` (policy router with single-hop fallback cap).
- **Document Intelligence (`knowledge/intelligence.py`):** Policy version diffing, numeric contradiction detection (unit-normalized to avoid false positives), freshness review tracking, missing-section checklists, and evidence-backed compliance reports.
- **LangGraph 8-Node Workflow (`agents/workflow.py`):** `supervisor` (direct prompt-injection block + HITL gate) → `query_planner` → `retrieval_router` → `research_agent` → `knowledge_graph_agent` / `document_comparison_agent` → `response_generator` → `evidence_verifier`, persisted via `SqliteSaver`.
- **RBAC-Enforced MCP Server (`mcp_server/server.py`):** Exposes 8 typed, audited tools on `mcp` SDK v2 (`MCPServer`): `list_authorized_documents`, `search_documents`, `retrieve_document_section`, `search_knowledge_graph`, `compare_document_versions`, `verify_citations`, `get_document_metadata`, and `generate_research_report`.
- **Enterprise Security Stack (`backend/security/`):** Salted PBKDF2-HMAC-SHA256 passwords, HS256 JWT tokens, 4 RBAC roles, strict workspace isolation, PII redaction, direct/indirect prompt-injection scanning, sliding-window rate limiting, permission-aware semantic cache keyed by `acl_signature`, and zero-overwrite secure deletion.
- **13-Page Zero-Build Web UI (`frontend/`):** Landing, Login/Workspace Switch, Dashboard, Document Management, Knowledge Base Explorer, AI Chat (SSE streaming + clickable citations), Agent Timeline & HITL, Knowledge Graph Explorer, Document Comparison, Retrieval Comparison, Evaluation Dashboard, Observability & Audit, and Settings — with light/dark themes.

## Application Screenshot (Live Verified)

Captured directly from the running Cognira AI application at `http://127.0.0.1:8080/` (Dark Mode, real backend metrics across 110 seeded synthetic BFSI documents, 141 graph nodes / 803 edges, 134 ACL-scoped wiki pages, 0 JS console errors, 0 HTTP failures across 12 live E2E browser checks):

![Cognira AI Live Dashboard (Dark Mode)](docs/screenshots/dashboard-dark-live.png)

## Actual Measured Benchmark Results (Held-Out Split)

Evaluated locally on CPU across **115 held-out questions** and **110 synthetic BFSI documents** (`deterministic_local`, actual API cost `$0.00`; modeled planning reference `$0.15/1M in, $0.60/1M out`):

![6-Strategy Retrieval Benchmark](benchmarks/retrieval_benchmark.svg)

| Strategy | Recall@5 | Recall@10 | Precision@5 | MRR | nDCG@5 | Citation Prec | Hallucination | ACL Leaks | p50 ms | p95 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `bm25` | 0.997 | 0.997 | 0.256 | 0.996 | 0.994 | 1.000 | 0.000 | 0 | 6.7 | 11.9 |
| `vector` | 0.971 | 0.988 | 0.250 | 0.993 | 0.968 | 1.000 | 0.000 | 0 | 6.3 | 9.0 |
| `hybrid` | 0.985 | 0.989 | 0.252 | 0.996 | 0.987 | 1.000 | 0.000 | 0 | 9.9 | 13.0 |
| `pageindex` | 0.662 | 0.670 | 0.165 | 0.709 | 0.672 | 1.000 | 0.000 | 0 | 21.0 | 32.5 |
| `graphrag` | 0.989 | 0.996 | 0.254 | 0.996 | 0.989 | 1.000 | 0.000 | 0 | 39.3 | 119.8 |
| `adaptive` | 0.989 | 0.996 | 0.254 | 0.996 | 0.989 | 1.000 | 0.000 | 0 | 14.8 | 132.9 |

**Benchmark Caveat (Read Before Comparing):** 96 of the 110 documents are templated synthetic records with unique control IDs (`BFSI-CTRL-0042`), which inflates lexical Recall@5 above messy real-world PDFs. Deterministic `pageindex` scored `0.662` because short templated docs lack deep multi-level chapter hierarchies and no LLM reasoning step was enabled. Raw results: [`benchmarks/benchmark_results.json`](benchmarks/benchmark_results.json) and [`benchmarks/benchmark_raw_rows.csv`](benchmarks/benchmark_raw_rows.csv).

**Optimization Timing (`benchmarks/optimization_comparison.json`):** Cold index build + Hybrid RAG `535.38 ms` → warm in-memory index `7.52 ms` (**71.19x speedup**) → permission-aware cache hit `0.30 ms` (**1,784.6x vs cold**).

## Quick Start (Windows PowerShell)

```powershell
git clone https://github.com/somasekharreddydanda/cognira-ai.git
cd cognira-ai
.\scripts\setup.ps1
.\scripts\start.ps1
```

Open **http://127.0.0.1:8080/** (OpenAPI docs at `/docs`, Prometheus metrics at `/metrics`).

Local-only demo accounts (seeded when `COGNIRA_SEED_DEMO_USERS=true`; **disable in production**):
- `admin@cognira.local` / `CogniraAdmin!2026` (`ws-bfsi-default`)
- `analyst@cognira.local` / `CogniraAnalyst!2026` (`ws-bfsi-default`)
- `risk@cognira.local` / `CogniraRisk!2026` (`ws-bfsi-default`)
- `viewer@cognira.local` / `CogniraViewer!2026` (`ws-bfsi-default`, restricted access)
- `sandbox@cognira.local` / `CogniraAdmin!2026` (`ws-retail-isolated`, tenant isolation demo)

## Testing, MCP Demo & CI Gate

```powershell
.\scripts\run_tests.ps1                                         # 15 pytest tests (security, retrieval, PDF/DOCX, agents, MCP)
python mcp_server/client_demo.py                                # Invoke MCP v2 tools with RBAC
python -m evaluation.gate benchmarks/benchmark_results.json     # EvalGate CI check (exit 0/1/2)
```

## Documentation Index

- **Phase 1 Upstream Audit:** [`reference-project-analysis.md`](docs/reference-project-analysis.md) · [`existing-architecture.md`](docs/existing-architecture.md) · [`feature-gap-analysis.md`](docs/feature-gap-analysis.md) · [`original-contributions.md`](docs/original-contributions.md)
- **Learning Guides (01–22):** Start at [`docs/01-business-problem.md`](docs/01-business-problem.md) through [`docs/22-limitations-and-improvements.md`](docs/22-limitations-and-improvements.md) (HLD, LLD, DB, Ingestion, RAG, PageIndex, GraphRAG, LangGraph, MCP, Memory, Security, Evaluation, Optimization, Observability, Testing, Deployment, Trace, ADRs, Limitations).
- **Examples & Operations:** [`examples/api_examples.md`](examples/api_examples.md) · [`infrastructure/aws/architecture.md`](infrastructure/aws/architecture.md) · [`infrastructure/backup_recovery.md`](infrastructure/backup_recovery.md)

## Known Limitations

- Default synthesis is deterministic/extractive (zero hallucination, zero cost); plug in an OpenAI-compatible or local Ollama endpoint for generative synthesis.
- Pure-NumPy TF-IDF/SVD embeddings replaced `scikit-learn` due to a Windows Application Control DLL block; dense neural models (e.g., BGE-M3) are not enabled locally.
- Local OCR (Tesseract), Docker, Terraform, PostgreSQL+`pgvector`, Neo4j, Redis, and Langfuse are optional / not installed on the authoring host (`infrastructure/` blueprints are statically authored, not runtime-executed locally).
- Frontend uses zero-build modular ES2022 because `node`/`npm` were unavailable on the authoring host.

## Upstream Acknowledgements

- **VectifyAI/OpenKB** (`ff54396e575ee6feb0113b631a34caa082b441cc`, Apache-2.0) — OKF wiki directory layout, YAML frontmatter, and wikilink contract.
- **VectifyAI/PageIndex** (`75804be856f44098d955f677d2b6ac83e8a5a4dd`, MIT) — Hierarchical document tree JSON schema.
- See [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) and [`LICENSE`](LICENSE) (MIT for Cognira AI original code).
