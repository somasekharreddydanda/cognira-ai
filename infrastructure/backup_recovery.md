# Backup & Recovery Guide

## Local SQLite Mode
1. **Hot backup:** Use Python's `sqlite3.Connection.backup()` against `data/cognira.db` and `data/langgraph_checkpoints.db` (safe while WAL mode is active).
2. **File backup:** Archive `data/uploads/` and `data/wiki/` alongside the DB snapshots.
3. **Restore:** Stop uvicorn, restore DB files (remove stale `-wal`/`-shm` files), restore `uploads/` and `wiki/`, restart uvicorn, and verify `GET /ready`.

## Production PostgreSQL Mode
- Enable automated RDS point-in-time recovery (7–35 days), S3 versioning with AES-256 SSE, and quarterly restore drills verifying `GET /ready` and EvalGate smoke tests.
