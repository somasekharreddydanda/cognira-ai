# Original Contributions of Cognira AI

Cognira AI is an original modular-monolith enterprise knowledge intelligence platform built for BFSI document intelligence. It preserves attribution to OpenKB (Apache-2.0) and PageIndex (MIT) while adding substantive original engineering.

## Clearly Separated Upstream Reuse vs. Original Work

### Adapted Concepts / Schema Contracts (Attributed)
1. **OpenKB OKF Wiki Vault Contract** (`wiki/summaries/`, `wiki/concepts/`, `wiki/entities/`, `wiki/sources/`, `index.md`, `log.md`, `AGENTS.md`, `[[wikilinks]]`, line-anchored YAML frontmatter) — adapted cleanly in `knowledge/openkb_adapter.py`.
2. **PageIndex Hierarchical Tree JSON Schema** (`doc_name`, `doc_description`, `toc_source`, recursive `structure` with 4-digit `node_id`, `start_index`, `end_index`, `summary`, `nodes`) — adapted cleanly in `knowledge/pageindex_adapter.py`.
3. **EvalGate-style Regression Gating Pattern** — inspired by the author's independent `evalgate-llm` project (`exit 0/1/2` pass/fail/error CI gate) and integrated into `evaluation/gate.py`.

### Original Engineering Built in Cognira AI
1. **Multi-tenant BFSI Relational Data Layer (`backend/db/`)** — SQLAlchemy 2.x + Alembic schema for workspaces, users, documents, versions, ACLs, chunks, extracted tables, ingestion jobs, graph nodes/edges, wiki pages, conversations, agent runs/traces, approvals, cache entries, feedback, audit logs, and evaluation runs.
2. **Six-Strategy Retrieval Engine (`retrieval/`)** — Unified, ACL-filtered interfaces for:
   - BM25 keyword search (`rank-bm25`)
   - Dense vector search (`LocalSVDEmbedder` CPU zero-cost embeddings with pluggable external embedder interface)
   - Hybrid RAG (Reciprocal Rank Fusion + lexical/semantic reranking + context compression + dedup)
   - Vectorless RAG (PageIndex tree + OpenKB wiki navigation with deterministic reasoning fallback)
   - GraphRAG (typed BFSI entity/relation extraction, NetworkX + SQLite multi-hop BFS, optional Neo4j Cypher adapter, graph+vector fusion)
   - Adaptive Agentic RAG (measurable query router + confidence-triggered fallback + retry budget)
3. **Permission-Safe Wiki Compilation (`knowledge/openkb_adapter.py`)** — Prevents OpenKB's global wiki leakage by tagging every summary/concept/entity contribution with source `doc_id`s and filtering every rendered claim/page dynamically against the caller's authorized document set.
4. **Document Intelligence Suite (`knowledge/intelligence.py`)** — Automated version diffing, cross-document contradiction detection (numeric thresholds, dates, policy mandates), missing-information checks, freshness scoring, and evidence-backed compliance report generation.
5. **LangGraph 8-Responsibility Agent Workflow (`agents/workflow.py`)** — Explicit typed `TypedDict` state, conditional routing, SQLite checkpointing, replay/resume, parallel retrieval, execution token/step budgets, HITL approval gates, and structured non-CoT execution traces (honestly distinguishing LLM-driven vs. deterministic local execution).
6. **Standalone RBAC-Enforced MCP Server (`mcp/server.py`)** — 8 typed tools (`search_documents`, `retrieve_document_section`, `search_knowledge_graph`, `compare_document_versions`, `verify_citations`, `get_document_metadata`, `generate_research_report`, `list_authorized_documents`) with input validation, workspace/ACL enforcement, timeouts, structured error envelopes, and audit logging.
7. **Enterprise Security Stack (`backend/security/`)** — Salted PBKDF2 password hashing, HMAC-signed JWT-compatible bearer tokens, RBAC + doc-level ACLs, workspace isolation, PII redaction, prompt-injection defense (direct queries + indirect document content), rate limiting, permission-aware semantic cache invalidation, and secure deletion.
8. **Zero-Build Enterprise Web Application (`frontend/`)** — 13 functional pages wired to real backend APIs, SSE streaming chat with clickable citations, interactive SVG Knowledge Graph explorer, real-data SVG benchmark/observability charts, light/dark themes, responsive navigation.
9. **Reproducible BFSI Evaluation Corpus & Benchmark Suite (`datasets/`, `evaluation/`, `benchmarks/`)** — 110 synthetic banking/insurance/payments documents (including versioned pairs, tables, intentional contradictions, and restricted compliance docs) and 220 evaluation questions across all 8 categories with held-out split, true multi-doc `Recall@K`, `Precision@K`, `MRR`, `nDCG`, faithfulness, citation precision/completeness, hallucination rate, latency p50/p95, tokens, and separated actual vs. modeled cost.
10. **Windows-Safe Observability, CI/CD & Documentation** — OpenTelemetry tracing, Prometheus metrics, GitHub Actions CI, Docker/Compose & optional AWS Terraform blueprints, 22 beginner-to-advanced learning guides grounded in the implemented source.
