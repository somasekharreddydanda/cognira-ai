# Security Policy

## Scope & Threat Model
Cognira AI treats all uploaded documents and external queries as **untrusted input**. Controls include:
- Salted PBKDF2-HMAC-SHA256 password hashing & HMAC-SHA256 JWT tokens.
- Mandatory authentication on all `/api/v1/*` routes (except login & demo-account discovery in local dev).
- Workspace isolation & document-level ACLs across retrieval, PageIndex trees, OpenKB wiki pages, GraphRAG, semantic cache, and MCP tools.
- Direct & indirect prompt-injection scanning (`backend/security/injection.py`).
- PII redaction on logs, traces, and audit trails (`backend/security/pii.py`).
- Sliding-window rate limiting and best-effort secure deletion.

## Production Deployment Checklist
- Set `COGNIRA_ENV=production`
- Set `COGNIRA_SEED_DEMO_USERS=false`
- Provide a strong 32+ byte random `COGNIRA_SECRET_KEY` via secret manager
- Terminate TLS 1.3 at a reverse proxy / ALB and restrict `COGNIRA_CORS_ORIGINS`
- Replace SQLite/in-memory rate limiter with PostgreSQL (`pgvector`) + Redis for multi-node HA

## Reporting a Vulnerability
Please report suspected vulnerabilities privately via GitHub Security Advisories or email rather than opening a public issue containing exploit payloads.
