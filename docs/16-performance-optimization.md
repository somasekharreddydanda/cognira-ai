# 16 — Performance Optimization

## Optimizations Implemented
1. **In-memory ACL-keyed BM25 + SVD index caching (`retrieval/engine.py`)** invalidated whenever `acl_signature` changes.
2. **Concurrent BM25 + Dense Vector retrieval** inside Hybrid RAG via `ThreadPoolExecutor(max_workers=2)`.
3. **Permission-aware exact + semantic SQLite cache (`backend/security/cache.py`)** returning cached verified answers without re-running LangGraph.
4. **Pure-NumPy economy SVD** eliminating `scikit-learn` DLL startup overhead.
5. **SQLite WAL mode & composite indexes** (`ix_documents_ws_status`, `ix_chunks_ws_doc`, `ix_graph_edges_ws_src`).
6. **Bounded retrieval deduplication, token budgets, and single-hop fallback cap** preventing runaway cost/latency loops.

## Real Measured Before/After Timing (`benchmarks/optimization_comparison.json`)
Measured across 5 representative BFSI queries on local CPU (`Windows 11, 12 cores, 110 docs`):
- **Cold index build + Hybrid RAG:** `535.38 ms` average
- **Warm in-memory index + Hybrid RAG:** `7.52 ms` average (**71.19x speedup**)
- **Permission-aware exact cache hit:** `0.30 ms` average (**1,784.6x speedup vs cold**)
