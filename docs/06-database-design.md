# 06 — Database Design

Cognira AI uses **SQLAlchemy 2.x** with **SQLite in WAL mode** locally and clean migration readiness for **PostgreSQL 16** via Alembic (`backend/db/alembic/`).

```mermaid
erDiagram
    WORKSPACES ||--o{ USERS : contains
    WORKSPACES ||--o{ DOCUMENTS : owns
    DOCUMENTS ||--o{ DOCUMENT_CHUNKS : splits_into
    DOCUMENTS ||--o{ EXTRACTED_TABLES : contains
    DOCUMENTS ||--o{ INGESTION_JOBS : tracks
    DOCUMENTS ||--o{ GRAPH_EDGES : grounds
    WORKSPACES ||--o{ WIKI_PAGES : compiles
    WORKSPACES ||--o{ GRAPH_NODES : stores
    USERS ||--o{ CONVERSATIONS : starts
    CONVERSATIONS ||--o{ CONVERSATION_MESSAGES : contains
    WORKSPACES ||--o{ AGENT_RUNS : records
    WORKSPACES ||--o{ CACHE_ENTRIES : caches
    WORKSPACES ||--o{ AUDIT_LOGS : logs
    WORKSPACES ||--o{ EVALUATION_RUNS : benchmarks
```

## Important Design Choices
- **Composite indexes:** `(workspace_id, status)` and `(workspace_id, doc_family_id, version_number)` keep listing and version queries fast.
- **Unique constraints:** `(document_id, chunk_index)`, `(workspace_id, slug)` on wiki pages, and `(workspace_id, node_key)` on graph nodes make re-indexing idempotent.
- **ACL columns directly on `documents`:** `allowed_roles`, `allowed_users`, `classification`, and `workspace_id` ensure authorization is never bolted on as an afterthought.
- **SQLite WAL pragmas:** Enabled on every connection (`journal_mode=WAL`, `foreign_keys=ON`, `busy_timeout=15000`) to reduce lock errors under concurrent reads/writes.
