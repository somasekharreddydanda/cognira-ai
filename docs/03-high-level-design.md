# 03 — High-Level Design (HLD)

```mermaid
flowchart TB
    UI["Web App (frontend/ — 13 Pages, ES2022 SPA)"] -->|REST + SSE + JWT| API["FastAPI Backend (backend/main.py)"]
    MCPClient["External AI Client / Demo"] -->|MCP SDK v2| MCP["MCP Server (mcp_server/server.py — 8 Tools)"]

    API --> Sec["Security Layer: Auth / RBAC / ACL / PII / Injection / Rate Limit / Cache"]
    MCP --> Sec

    Sec --> Ing["Ingestion Pipeline (parser, chunker, dedup, versioning)"]
    Sec --> Agents["LangGraph Workflow (8 Nodes + SqliteSaver)"]
    Sec --> Intel["Document Intelligence (diff, contradictions, freshness, reports)"]

    Ing --> DB["SQLite (WAL) / Optional PostgreSQL+pgvector"]
    Ing --> PI["PageIndex Adapter (Hierarchical Trees)"]
    Ing --> OKB["OpenKB Adapter (ACL-Scoped OKF Wiki)"]
    Ing --> KG["Graph Store (NetworkX + SQLite / Optional Neo4j)"]

    Agents --> Ret["Retrieval Engine (BM25, SVD Vector, Hybrid RRF, PageIndex, GraphRAG, Adaptive)"]
    Ret --> DB
    Ret --> PI
    Ret --> KG

    API --> Obs["Observability (Prometheus /metrics + OTel Spans + Audit Log)"]
    Eval["Evaluation Harness & Gate (evaluation/)"] --> Ret
```

## Why a Modular Monolith?
A single deployable FastAPI service avoids distributed RPC overhead, simplifies transactional cleanup across chunks/wiki/graph/cache on document deletion, and runs cleanly on a single Windows or Linux laptop with zero cloud spend — while keeping strict folder boundaries (`backend/`, `agents/`, `retrieval/`, `knowledge/`, `mcp_server/`, `evaluation/`) so heavy components can be split into microservices later if traffic demands it.
