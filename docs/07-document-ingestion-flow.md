# 07 — Document Ingestion Flow

```mermaid
sequenceDiagram
    participant U as User / API Client
    participant API as POST /api/v1/documents/upload
    participant P as pipeline.py
    participant Pars as parser.py
    participant Sec as Injection & PII Scanner
    participant DB as SQLite + Disk
    participant K as PageIndex + Wiki + Graph

    U->>API: Upload file(s) + metadata + allowed_roles
    API->>P: ingest_document()
    P->>P: Validate extension, size & SHA-256 dedup
    P->>DB: Insert Document (status=processing) + IngestionJob
    P->>Pars: Parse PDF/DOCX/TXT/MD/CSV/HTML + extract tables
    P->>Sec: Scan indirect prompt injection & detect PII
    P->>K: Build PageIndex tree + chunk with overlap
    P->>K: Compile ACL-tagged OpenKB wiki + GraphRAG entities/edges
    P->>DB: Commit status=indexed + invalidate workspace cache
    P-->>U: JSON summary (doc_id, version, chunks, tables, flags, duration_ms)
```

## What Happens on Failure or Duplicate?
- **Exact duplicate (same SHA-256 in workspace):** Returns `status: "duplicate"` without creating orphan chunks or graph edges.
- **Unsupported extension (e.g., `.exe`) or empty file:** Rejected immediately with `ValueError` before touching storage.
- **Parse failure mid-pipeline:** Marks `Document.status="failed"`, increments `retry_count`, stores `error_message` on both `Document` and `IngestionJob`. Calling `POST /api/v1/documents/{id}/retry` cleans partial artifacts and re-runs cleanly.
- **Secure deletion (`DELETE /api/v1/documents/{id}`):** Zero-overwrites small stored files, unlinks disk file, deletes chunks/tables/graph edges/orphan nodes, removes wiki references, clears text fields, marks `status="deleted"`, and invalidates workspace caches.
