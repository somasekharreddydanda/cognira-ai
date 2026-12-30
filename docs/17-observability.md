# 17 — Observability

## Three Telemetry Pillars Implemented
1. **Metrics (`backend/observability/metrics.py` + `GET /metrics`):** Prometheus counters & histograms for HTTP requests/latency, retrieval queries/latency by strategy, ingestion outcomes, security events (injection blocks, authz denies, rate limits), and MCP tool calls.
2. **Tracing (`backend/observability/tracing.py` + `GET /api/v1/observability/spans`):** OpenTelemetry `TracerProvider` recording spans (`api.retrieve`, `agent.research`) into a bounded in-memory ring buffer (`maxlen=400`) rendered live in the Observability UI page.
3. **Audit Logging (`backend/security/audit.py` + `GET /api/v1/audit`):** Persistent, PII-redacted database audit trail for logins, uploads, ACL edits, deletes, chats, approvals, and MCP tool calls.

**Optional External Hook:** Setting `COGNIRA_LANGFUSE_HOST` flips the Settings/Observability indicator to configured; Langfuse SDK streaming export is noted honestly as optional and not installed locally.
