"""Explicit typed state schema for the Cognira LangGraph workflow."""

from __future__ import annotations

from typing import Any, TypedDict


class CogniraAgentState(TypedDict, total=False):
    run_id: str
    thread_id: str
    workspace_id: str
    user_id: str
    user_email: str
    user_role: str
    user_department: str
    raw_query: str
    redacted_query: str
    strategy_override: str
    top_k: int
    filters: dict[str, Any]
    intent: str
    subtasks: list[str]
    strategy_selected: str
    routing_rationale: str
    evidence: list[dict[str, Any]]
    graph_paths: list[str]
    comparison_summary: dict[str, Any]
    verification: dict[str, Any]
    final_answer: str
    citations: list[dict[str, Any]]
    execution_mode: str
    fallback_reason: str
    requires_approval: bool
    approval_reason: str
    blocked: bool
    block_reason: str
    retry_count: int
    max_retries: int
    tokens_used: int
    token_budget: int
    actual_cost_usd: float
    modeled_reference_cost_usd: float
    trace: list[dict[str, Any]]
    acl_signature: str
    latency_ms: float
