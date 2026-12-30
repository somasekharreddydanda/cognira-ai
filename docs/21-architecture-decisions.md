# 21 — Architecture Decision Records (ADRs)

## ADR-001: Adapter Integration vs. Forking OpenKB / PageIndex
- **Decision:** Integrate OpenKB (Apache-2.0) and PageIndex (MIT) via clean format/schema adapters (`knowledge/openkb_adapter.py`, `knowledge/pageindex_adapter.py`).
- **Why:** OpenKB HEAD pins `openai==2.44.0` + `pageindex==0.3.0.dev3`, conflicting with PageIndex `0.8.13` (`openai>=2.45.0`) and host `openai==3.62.2`. Adapters avoid dependency hell and allow ACL-safe wiki compilation.

## ADR-002: Pure-NumPy TF-IDF + SVD vs. scikit-learn / Heavy Neural Embedders
- **Decision:** Use `_LocalTfidfSVD` (pure NumPy `np.linalg.svd`) for default CPU embeddings.
- **Why:** `sklearn` hit a Windows Application Control DLL block on `_seq_dataset`, and no GPU is present locally. Pluggable external embedders can be added later without changing the retrieval interface.

## ADR-003: Zero-Build Modular ES2022 SPA vs. React + Vite + Tailwind
- **Decision:** Build `frontend/` as a zero-build, zero-CDN ES2022 SPA served directly by FastAPI.
- **Why:** `node`/`npm` are absent in the authoring environment. Shipping an uncompiled/unverified React TypeScript bundle would violate our honesty policy; the ES2022 SPA gives all 13 pages live, fast, and 100% browser-verified.

## ADR-004: Modular Monolith + SQLite WAL Default
- **Decision:** Single FastAPI service backed by SQLite WAL (with Alembic migrations + optional Postgres/Neo4j/Redis Docker profile).
- **Why:** Zero cloud cost, atomic local deletion across DB + graph + wiki + cache, and clean package boundaries ready for service extraction when scale justifies it.

## ADR-005: `mcp_server/` Package Name
- **Decision:** Avoid naming the folder `mcp/`.
- **Why:** Prevents shadowing the official `mcp` v2 PyPI SDK (`MCPServer`).

## ADR-006: Synchronous `SqliteSaver` in Threadpool vs. `AsyncSqliteSaver`
- **Decision:** Validate inputs upfront and invoke `SqliteSaver` inside FastAPI's threadpool.
- **Why:** Prevents a known Windows `aiosqlite` event-loop hang when domain errors escape async checkpoint contexts.
