# 04 — Low-Level Design (LLD)

## Module Responsibilities & Key Functions

| File | Primary Symbols | Purpose |
| --- | --- | --- |
| `backend/config.py` | `Settings`, `get_settings()` | Typed env config (`COGNIRA_*`), auto-creates data dirs, blocks empty prod secret |
| `backend/db/models.py` | `Workspace`, `User`, `Document`, `DocumentChunk`, `ExtractedTable`, `IngestionJob`, `WikiPage`, `GraphNode`, `GraphEdge`, `Conversation`, `AgentRun`, `CacheEntry`, `AuditLog`, `EvaluationRun` | 14 relational SQLAlchemy 2.x tables |
| `backend/db/session.py` | `init_db()`, `get_db()`, `session_scope()` | SQLite WAL pragmas (`foreign_keys=ON`, `busy_timeout=15000`) & pooling |
| `backend/llm.py` | `LLMProvider.generate()`, `estimate_tokens()`, `modeled_reference_cost()` | Routes to external OpenAI-compatible API or honest `deterministic_local` extractive synthesizer |
| `backend/ingestion/parser.py` | `parse_file()`, `parse_bytes()` | PDF (PyMuPDF + table finder), DOCX, CSV, HTML, MD, TXT |
| `backend/ingestion/chunker.py` | `chunk_pages()` | Section-aware overlap chunking preserving `section_title` & `page_number` |
| `backend/ingestion/pipeline.py` | `ingest_document()`, `retry_document_ingestion()`, `delete_document_securely()` | Dedup, versioning, indirect injection flagging, PageIndex/Wiki/Graph orchestration, secure wipe |
| `knowledge/pageindex_adapter.py` | `build_tree_from_pages()`, `flatten_tree_nodes()`, `search_tree_nodes()` | PageIndex-compatible JSON trees & deterministic search |
| `knowledge/openkb_adapter.py` | `compile_document_to_wiki()`, `list_authorized_wiki_pages()`, `strip_ghost_wikilinks()` | ACL-safe OKF wiki compiler, lossless frontmatter, lint |
| `knowledge/graph_store.py` | `index_document_graph()`, `query_graph_multihop()`, `export_subgraph_json()` | BFSI entity/relation extraction, NetworkX BFS, Neo4j Cypher preview |
| `knowledge/intelligence.py` | `compare_documents()`, `detect_contradictions()`, `check_freshness()`, `check_missing_information()`, `generate_evidence_report()` | Policy diffing, contradiction scans, freshness & reports |
| `retrieval/engine.py` | `_LocalTfidfSVD`, `route_query()`, `retrieve()` | Pure-NumPy SVD embeddings, BM25, RRF fusion, reranker, adaptive router |
| `retrieval/metrics.py` | `compute_recall_at_k()`, `compute_hit_rate_at_k()`, `compute_precision_at_k()`, `compute_mrr()`, `compute_ndcg_at_k()` | True multi-doc metrics separated from Hit Rate |
| `agents/workflow.py` | `run_agent_workflow()`, `verify_answer_citations()` | 8-node LangGraph StateGraph + `SqliteSaver` + HITL + injection blocking |
| `mcp_server/server.py` | `mcp_app` (`MCPServer`) + 8 `@mcp_app.tool()` functions | Standalone typed RBAC MCP server |
| `evaluation/harness.py` & `gate.py` | `run_benchmark()`, `evaluate_gate()` | 6-strategy benchmark + EvalGate CI exit codes `0/1/2` |
