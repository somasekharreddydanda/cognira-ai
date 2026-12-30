"""Prometheus metrics registry for Cognira AI."""

from __future__ import annotations

from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

HTTP_REQUESTS = Counter(
    "cognira_http_requests_total",
    "Total HTTP requests handled by Cognira AI",
    ["method", "path", "status"],
)

HTTP_LATENCY_MS = Histogram(
    "cognira_http_latency_ms",
    "HTTP request latency in milliseconds",
    ["method", "path"],
    buckets=(5, 15, 50, 100, 250, 500, 1000, 2500, 5000),
)

RETRIEVAL_QUERIES = Counter(
    "cognira_retrieval_queries_total",
    "Retrieval queries executed by strategy and cache state",
    ["strategy", "cache_hit"],
)

RETRIEVAL_LATENCY_MS = Histogram(
    "cognira_retrieval_latency_ms",
    "Retrieval execution latency in milliseconds",
    ["strategy"],
    buckets=(2, 10, 25, 50, 100, 250, 500, 1000, 3000),
)

INGESTION_DOCS = Counter(
    "cognira_ingestion_documents_total",
    "Documents processed by ingestion pipeline",
    ["status", "file_ext"],
)

SECURITY_EVENTS = Counter(
    "cognira_security_events_total",
    "Security events triggered (injection, authz_deny, rate_limit)",
    ["event_type"],
)

MCP_TOOL_CALLS = Counter(
    "cognira_mcp_tool_calls_total",
    "MCP tool invocations by tool name and outcome",
    ["tool", "outcome"],
)


def metrics_payload() -> tuple[bytes, str]:
    return generate_latest(), CONTENT_TYPE_LATEST
