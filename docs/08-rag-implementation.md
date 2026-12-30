# 08 — RAG Implementation (BM25, Pure-NumPy Dense SVD, Hybrid RRF & Reranking)

## Why Six Strategies Instead of Just One?
No single retrieval strategy dominates every query type:
- **BM25 (`rank-bm25`)** excels at exact regulatory IDs (`PCI-DSS`, `BFSI-CTRL-0042`, `MT103`).
- **Dense Vector (`_LocalTfidfSVD` in `retrieval/engine.py`)** captures co-occurring terminology in a compact 64-dim L2-normalized latent space using pure NumPy (`np.linalg.svd`). We replaced `scikit-learn` after encountering a Windows Application Control DLL block on `_seq_dataset` — making imports faster and portable!
- **Hybrid RAG** runs BM25 and Dense Vector concurrently (`ThreadPoolExecutor`), fuses their rankings using **Reciprocal Rank Fusion (RRF)**:
  $$\text{RRF}(d) = \sum_{r \in \text{rankings}} \frac{1}{60 + \text{rank}_r(d)}$$
  then applies a deterministic cross-score reranker (`0.55 * query_coverage + 0.25 * heading_coverage + phrase_boost + min(0.2, rrf * 4)`) with deduplication.
- **PageIndex Tree** navigates hierarchical sections without fixed-window chunk splits.
- **GraphRAG** adds multi-hop BFS relation paths fused with vector/BM25 evidence.
- **Adaptive Router (`route_query`)** chooses a strategy per query based on measurable lexical cues and falls back once to Hybrid RRF if initial `bm25`/`pageindex` results are empty or weak (`< 0.25`).

## ACL Enforcement Rule
Before ANY index is built or queried, `list_authorized_documents()` filters documents by `(workspace_id, is_deleted, role/user ACL)`. Unauthorized documents **never enter the BM25 corpus, SVD matrix, tree list, or graph** for that caller.
