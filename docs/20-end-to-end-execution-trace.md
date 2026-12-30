# 20 — End-to-End Execution Trace

Let's trace `POST /api/v1/chat/stream` with:
`"Compare LCR and NSFR minimum ratios between version 1 and version 2 of the Basel III Liquidity policy."`

1. **HTTP Middleware (`backend/main.py`):** Checks sliding-window rate limiter; records start timestamp for Prometheus `cognira_http_latency_ms`.
2. **Auth Dependency (`backend/security/auth.py`):** Verifies HS256 JWT signature & expiry; loads active `User` → builds `CurrentUser`.
3. **ACL Signature (`backend/security/rbac.py`):** Fetches caller's visible docs and hashes sorted `(id, version, updated_at)`.
4. **Cache Check (`backend/security/cache.py`):** Queries `cache_entries` scoped to `(workspace, role, dept, strategy, acl_signature)`. Miss on first call.
5. **LangGraph Workflow (`agents/workflow.py`):**
   - `supervisor`: passes injection check; sets `intent="comparison"`.
   - `query_planner`: splits subtasks.
   - `retrieval_router`: detects `"compare"` + `"version"` → selects `combined`.
   - `research_agent`: runs BM25 + SVD vector + PageIndex + GraphRAG via RRF fusion; returns `bfsi-basel-lcr-v1` and `bfsi-basel-lcr-v2`.
   - `document_comparison_agent`: calls `compare_documents()` & `detect_contradictions()`, surfacing `LCR 100% -> 115%`, `NSFR 100% -> 105%`.
   - `response_generator`: synthesizes extractive cited answer (`deterministic_local`, actual cost `$0.00`).
   - `evidence_verifier`: validates inline `[doc_id p.X]` citations (`citation_precision = 1.0`).
6. **Persistence & Streaming:** Saves checkpoint to `langgraph_checkpoints.db`, writes `agent_runs` + `conversation_messages` + `audit_logs`, stores response in `cache_entries`, streams `event: trace`, `event: delta`, and `event: final` over SSE.
7. **Frontend (`frontend/app.js`):** Renders streamed text + clickable `[bfsi-basel-lcr-v2 p.1]` pills that open the Document Preview modal.
