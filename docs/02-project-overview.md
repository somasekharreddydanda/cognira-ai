# 02 — Project Overview

## Cognira AI in One Minute
Cognira AI is an **enterprise modular-monolith knowledge intelligence platform** built with Python (`FastAPI`, `SQLAlchemy`, `LangGraph`, `NetworkX`, `rank-bm25`, `NumPy`, `mcp` v2) and a zero-build responsive ES2022 web interface.

## Core Capabilities Implemented
1. Multi-format document ingestion (`.pdf`, `.docx`, `.txt`, `.md`, `.csv`, `.html`) with table extraction, SHA-256 deduplication, version families, retry, and secure deletion.
2. Six retrieval strategies behind one ACL-enforced API (`bm25`, `vector`, `hybrid`, `pageindex`, `graphrag`, `adaptive`).
3. Permission-safe OpenKB-compatible OKF wiki (`summaries/`, `concepts/`, `entities/`).
4. PageIndex-compatible hierarchical JSON tree indexing and navigation.
5. GraphRAG entity/relation extraction with NetworkX + SQLite persistence and multi-hop BFS.
6. Document Intelligence: version diffing, numeric contradiction detection, freshness checks, missing-info checklists, and evidence reports.
7. LangGraph 8-responsibility stateful workflow with SQLite checkpointing, HITL approval, injection blocking, and citation verification.
8. Standalone MCP server (`mcp_server/server.py`) exposing 8 typed, audited, RBAC-enforced tools.
9. 13-page web application with SSE streaming, clickable citations, interactive SVG knowledge graph, real-data charts, and light/dark themes.
10. Reproducible 110-doc / 220-question synthetic BFSI benchmark suite with CI regression gating (`evaluation/gate.py`).
