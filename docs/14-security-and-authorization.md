# 14 — Security and Authorization

## Controls Implemented (`backend/security/`)
- **Password Hashing (`auth.py`):** Salted PBKDF2-HMAC-SHA256 (`120,000` iterations) with constant-time `hmac.compare_digest()`.
- **Signed Tokens (`auth.py`):** HS256 JWT-compatible bearer tokens with expiration (`exp`). In `production` mode, missing or default `COGNIRA_SECRET_KEY` fails startup fast.
- **RBAC (`rbac.py`):** Four roles (`admin`, `compliance_analyst`, `risk_officer`, `viewer`) enforced via `require_permission()`.
- **Workspace Isolation & Doc ACLs (`rbac.py`):** Single predicate `can_access_document()` enforces `workspace_id`, `is_deleted=False`, `allowed_roles`, and `allowed_users` identically across REST API, BM25/SVD retrieval, PageIndex trees, GraphRAG, compiled OpenKB wiki, semantic cache, and MCP tools.
- **Wiki Cross-Doc Leak Fix (`openkb_adapter.py`):** Unlike upstream OpenKB's global `concepts/` pages, Cognira strips any `[[summaries/...]]` line whose source `doc_id` is not authorized for the caller.
- **PII Masking (`pii.py`):** Detects/redacts emails, SSNs, IBANs, Luhn-valid card PANs, phone numbers, and account numbers in traces and audit logs (plus opt-in ingestion masking).
- **Prompt Injection Defense (`injection.py`):** Flags direct high-severity query injections (blocking execution in `supervisor_node`) and tags indirect injection strings inside uploaded documents during ingestion.
- **Rate Limiting (`rate_limit.py`):** Thread-safe sliding-window limiter (`120 req/min` default, returning HTTP `429`).
- **Permission-Aware Caching (`cache.py`):** Keyed by SHA-256 of `(workspace_id, role, department, strategy, acl_signature, normalized_query)`. Any upload, version bump, ACL change, or deletion recomputes `acl_signature` and invalidates the workspace cache.
- **Secure Deletion (`pipeline.py`):** Zero-overwrites small disk files, deletes chunks/tables/graph edges/orphan nodes, scrubs wiki references, and purges caches.

## Honest Production Gaps
Local mode uses in-memory rate limiting (single node) and seeded demo passwords (must set `COGNIRA_SEED_DEMO_USERS=false` in prod). Multi-node deployments should move rate limiting/cache to Redis and authenticate users via enterprise OIDC/SSO.
