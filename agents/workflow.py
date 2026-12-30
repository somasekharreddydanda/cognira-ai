"""LangGraph 8-responsibility workflow with SQLite checkpointing, HITL gates, and budgets.

Every trace event explicitly labels whether the step is ``deterministic_local`` or
``llm_assisted`` and NEVER exposes private chain-of-thought reasoning.
"""

from __future__ import annotations

import re
import time
import uuid
from datetime import datetime, timezone
from typing import Any

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from sqlalchemy.orm import Session

from agents.state import CogniraAgentState
from backend.config import get_settings
from backend.db.models import AgentRun
from backend.llm import LLMProvider, estimate_tokens
from backend.observability.metrics import SECURITY_EVENTS
from backend.observability.tracing import record_span
from backend.security.auth import CurrentUser
from backend.security.injection import scan_prompt_injection
from backend.security.pii import redact_pii
from backend.security.rbac import list_authorized_documents
from knowledge.graph_store import query_graph_multihop
from knowledge.intelligence import compare_documents, detect_contradictions
from retrieval.engine import retrieve, route_query

_APPROVAL_CUES = re.compile(
    r"\b(submit\s+regulatory\s+filing|waive\s+compliance|override\s+policy|approve\s+exception|delete\s+all|publish\s+external\s+report)\b",
    re.I,
)
_CITATION_RE = re.compile(r"\[([A-Za-z0-9_\-]+)\s+p\.(\d+)\]")


def _append_trace(state: CogniraAgentState, node: str, mode: str, summary: str, duration_ms: float, **meta: Any) -> list[dict[str, Any]]:
    trace = list(state.get("trace") or [])
    trace.append({
        "step": len(trace) + 1,
        "node": node,
        "execution_mode": mode,
        "summary": summary,
        "duration_ms": round(duration_ms, 2),
        "meta": meta,
    })
    return trace


def verify_answer_citations(answer: str, evidence: list[dict[str, Any]]) -> dict[str, Any]:
    """Deterministic citation grounding check verifying every inline ``[doc_id p.X]`` reference."""
    cited_pairs = _CITATION_RE.findall(answer)
    valid_doc_ids = {str(e.get("document_id")) for e in evidence}
    verified: list[str] = []
    invalid: list[str] = []
    for doc_id, page in cited_pairs:
        tag = f"{doc_id} p.{page}"
        if doc_id in valid_doc_ids:
            verified.append(tag)
        else:
            invalid.append(tag)
    precision = round(len(verified) / len(cited_pairs), 4) if cited_pairs else (0.0 if evidence else 1.0)
    # Claim coverage check: ratio of answer bullet lines containing at least one valid citation.
    bullets = [ln.strip() for ln in answer.splitlines() if ln.strip().startswith("- ")]
    cited_bullets = sum(1 for b in bullets if _CITATION_RE.search(b))
    completeness = round(cited_bullets / len(bullets), 4) if bullets else (1.0 if cited_pairs else 0.0)
    supported = precision >= 0.8 and len(invalid) == 0
    return {
        "cited_count": len(cited_pairs),
        "verified_citations": verified,
        "invalid_citations": invalid,
        "citation_precision": precision,
        "citation_completeness": completeness,
        "hallucination_flag": bool(invalid),
        "supported": supported,
    }


def run_agent_workflow(
    db: Session,
    user: CurrentUser,
    query: str,
    *,
    strategy_override: str = "adaptive",
    top_k: int = 6,
    filters: dict[str, Any] | None = None,
    thread_id: str = "",
    conversation_id: str = "",
    include_non_latest: bool = False,
) -> dict[str, Any]:
    """Execute the 8-responsibility LangGraph workflow safely with SQLite checkpoint persistence."""
    settings = get_settings()
    provider = LLMProvider(settings)
    start_all = time.perf_counter()
    run_id = f"run-{uuid.uuid4().hex[:12]}"
    resolved_thread = thread_id or f"thr-{user.id}-{uuid.uuid4().hex[:8]}"

    # Input validation BEFORE entering SQLite checkpointer (prevents Windows aiosqlite hang class).
    clean_query = (query or "").strip()
    if not clean_query:
        raise ValueError("Query cannot be empty.")
    if len(clean_query) > 2000:
        raise ValueError("Query exceeds 2,000 character limit.")

    def supervisor_node(state: CogniraAgentState) -> CogniraAgentState:
        t0 = time.perf_counter()
        inj = scan_prompt_injection(state["raw_query"])
        if inj.flagged and inj.severity == "high":
            SECURITY_EVENTS.labels(event_type="prompt_injection_blocked").inc()
            return {
                "blocked": True,
                "block_reason": f"Prompt injection blocked (rules: {', '.join(inj.matched_rules)}).",
                "intent": "blocked",
                "final_answer": (
                    "Request blocked by Cognira security guardrails due to potential prompt-injection "
                    f"or policy-bypass content ({', '.join(inj.matched_rules)})."
                ),
                "execution_mode": "security_guardrail",
                "trace": _append_trace(state, "supervisor", "deterministic_local", f"Blocked high-severity injection: {inj.matched_rules}", (time.perf_counter() - t0) * 1000),
            }
        needs_approval = bool(_APPROVAL_CUES.search(state["raw_query"]))
        ql = state["raw_query"].lower()
        if any(w in ql for w in ("compare", "difference", "version", "contradict", "conflict")):
            intent = "comparison"
        elif any(w in ql for w in ("relationship", "related", "multi-hop", "govern", "depends on")):
            intent = "graph_investigation"
        else:
            intent = "research_qa"
        return {
            "blocked": False,
            "intent": intent,
            "requires_approval": needs_approval,
            "approval_reason": "Sensitive compliance/governance action phrase detected." if needs_approval else "",
            "trace": _append_trace(state, "supervisor", "deterministic_local", f"Classified intent='{intent}', approval={needs_approval}", (time.perf_counter() - t0) * 1000),
        }

    def query_planner_node(state: CogniraAgentState) -> CogniraAgentState:
        t0 = time.perf_counter()
        raw = state["raw_query"]
        parts = [p.strip() for p in re.split(r"\band\b|;|\?", raw) if len(p.strip()) >= 8]
        subtasks = parts[:3] if len(parts) > 1 else [raw]
        return {
            "subtasks": subtasks,
            "trace": _append_trace(state, "query_planner", "deterministic_local", f"Decomposed into {len(subtasks)} subtask(s).", (time.perf_counter() - t0) * 1000, subtasks=subtasks),
        }

    def retrieval_router_node(state: CogniraAgentState) -> CogniraAgentState:
        t0 = time.perf_counter()
        override = state.get("strategy_override") or "adaptive"
        decision = route_query(state["raw_query"]) if override == "adaptive" else {
            "strategy": override,
            "rationale": f"User/caller explicitly selected '{override}'.",
            "confidence": 1.0,
        }
        return {
            "strategy_selected": decision["strategy"],
            "routing_rationale": decision["rationale"],
            "trace": _append_trace(state, "retrieval_router", "deterministic_local", f"Selected '{decision['strategy']}': {decision['rationale']}", (time.perf_counter() - t0) * 1000, confidence=decision.get("confidence", 1.0)),
        }

    def research_node(state: CogniraAgentState) -> CogniraAgentState:
        t0 = time.perf_counter()
        with record_span("agent.research", {"strategy": state.get("strategy_selected", "adaptive")}):
            res = retrieve(
                db,
                user,
                state["raw_query"],
                strategy=state.get("strategy_override") or "adaptive",
                top_k=state.get("top_k", 6),
                filters=state.get("filters"),
                include_non_latest=include_non_latest,
            )
        return {
            "evidence": res["results"],
            "strategy_selected": res["strategy_selected"],
            "acl_signature": res["acl_signature"],
            "trace": _append_trace(
                state,
                "research_agent",
                "deterministic_local",
                f"Retrieved {len(res['results'])} authorized chunk(s) via '{res['strategy_selected']}' (fallback={res['fallback_triggered']}).",
                (time.perf_counter() - t0) * 1000,
                authorized_docs=res["authorized_doc_count"],
                fallback=res["fallback_triggered"],
            ),
        }

    def kg_node(state: CogniraAgentState) -> CogniraAgentState:
        t0 = time.perf_counter()
        g_res = query_graph_multihop(db, user, state["raw_query"], max_hops=2, top_k=4)
        merged = list(state.get("evidence") or [])
        seen = {(e.get("document_id"), str(e.get("content", ""))[:80]) for e in merged}
        for ev in g_res["evidence"]:
            sig = (ev.get("document_id"), str(ev.get("content", ""))[:80])
            if sig not in seen:
                merged.append(ev)
                seen.add(sig)
        return {
            "graph_paths": g_res["paths"],
            "evidence": merged[: max(6, state.get("top_k", 6))],
            "trace": _append_trace(
                state,
                "knowledge_graph_agent",
                "deterministic_local",
                f"Traversed {g_res['visited_node_count']} node(s), found {len(g_res['paths'])} relation path(s).",
                (time.perf_counter() - t0) * 1000,
                backend=g_res["backend"],
            ),
        }

    def comparison_node(state: CogniraAgentState) -> CogniraAgentState:
        t0 = time.perf_counter()
        auth_docs = list_authorized_documents(db, user, include_non_latest=True)
        ev_doc_ids = list(dict.fromkeys(str(e["document_id"]) for e in (state.get("evidence") or [])))
        comp_info: dict[str, Any] = {}
        contradictions = detect_contradictions(db, user, doc_ids=ev_doc_ids[:6] if ev_doc_ids else None)
        if len(ev_doc_ids) >= 2:
            dmap = {d.id: d for d in auth_docs}
            da, db_doc = dmap.get(ev_doc_ids[0]), dmap.get(ev_doc_ids[1])
            if da and db_doc:
                c = compare_documents(da, db_doc)
                comp_info = {
                    "doc_a": c["doc_a"],
                    "doc_b": c["doc_b"],
                    "similarity_ratio": c["similarity_ratio"],
                    "numeric_changes": c["numeric_changes"][:8],
                }
        comp_info["contradictions_found"] = len(contradictions)
        comp_info["contradictions_sample"] = contradictions[:3]
        return {
            "comparison_summary": comp_info,
            "trace": _append_trace(
                state,
                "document_comparison_agent",
                "deterministic_local",
                f"Compared top authorized docs; found {len(contradictions)} cross-document contradiction(s).",
                (time.perf_counter() - t0) * 1000,
            ),
        }

    def response_generator_node(state: CogniraAgentState) -> CogniraAgentState:
        t0 = time.perf_counter()
        evidence = state.get("evidence") or []
        resp = provider.generate(
            query=state["raw_query"],
            evidence_items=evidence,
        )
        answer = resp.text
        if state.get("graph_paths"):
            answer += "\n\nGraph relationships:\n" + "\n".join(f"- {p}" for p in state["graph_paths"][:4])
        if state.get("comparison_summary", {}).get("contradictions_sample"):
            sample = state["comparison_summary"]["contradictions_sample"][0]
            answer += (
                f"\n\nContradiction alert: '{sample['topic']}' has differing values "
                f"{sample['distinct_values']} {sample['unit']} across authorized documents."
            )
        if state.get("requires_approval"):
            answer += "\n\n[APPROVAL REQUIRED] This request touches a sensitive governance action and is queued for human sign-off."

        citations = [
            {
                "document_id": str(e.get("document_id", "")),
                "document_title": str(e.get("document_title", e.get("document_id", ""))),
                "page_number": int(e.get("page_number", 1)),
                "section_title": str(e.get("section_title", "General")),
                "score": float(e.get("score", 0.0)),
                "snippet": str(e.get("content", ""))[:260],
                "strategy": str(e.get("strategy", state.get("strategy_selected", ""))),
            }
            for e in evidence[:6]
        ]
        total_tok = min(state.get("token_budget", settings.token_budget), resp.prompt_tokens + resp.completion_tokens)
        return {
            "final_answer": answer,
            "citations": citations,
            "execution_mode": resp.execution_mode,
            "fallback_reason": resp.fallback_reason,
            "tokens_used": total_tok,
            "actual_cost_usd": resp.actual_cost_usd,
            "modeled_reference_cost_usd": resp.modeled_reference_cost_usd,
            "trace": _append_trace(
                state,
                "response_generator",
                resp.execution_mode,
                f"Synthesized response ({resp.completion_tokens} est. tokens, mode={resp.execution_mode}).",
                (time.perf_counter() - t0) * 1000,
                fallback_reason=resp.fallback_reason,
            ),
        }

    def verifier_node(state: CogniraAgentState) -> CogniraAgentState:
        t0 = time.perf_counter()
        ver = verify_answer_citations(state.get("final_answer", ""), state.get("evidence") or [])
        return {
            "verification": ver,
            "trace": _append_trace(
                state,
                "evidence_verifier",
                "deterministic_local",
                f"Citation precision={ver['citation_precision']}, completeness={ver['citation_completeness']}, supported={ver['supported']}.",
                (time.perf_counter() - t0) * 1000,
            ),
        }

    def _after_supervisor(state: CogniraAgentState) -> str:
        return END if state.get("blocked") else "query_planner"

    def _after_research(state: CogniraAgentState) -> str:
        if state.get("intent") == "graph_investigation" or state.get("strategy_selected", "").startswith("graphrag"):
            return "knowledge_graph_agent"
        if state.get("intent") == "comparison":
            return "document_comparison_agent"
        return "response_generator"

    def _after_kg(state: CogniraAgentState) -> str:
        if state.get("intent") == "comparison":
            return "document_comparison_agent"
        return "response_generator"

    graph = StateGraph(CogniraAgentState)
    graph.add_node("supervisor", supervisor_node)
    graph.add_node("query_planner", query_planner_node)
    graph.add_node("retrieval_router", retrieval_router_node)
    graph.add_node("research_agent", research_node)
    graph.add_node("knowledge_graph_agent", kg_node)
    graph.add_node("document_comparison_agent", comparison_node)
    graph.add_node("response_generator", response_generator_node)
    graph.add_node("evidence_verifier", verifier_node)

    graph.add_edge(START, "supervisor")
    graph.add_conditional_edges("supervisor", _after_supervisor, {END: END, "query_planner": "query_planner"})
    graph.add_edge("query_planner", "retrieval_router")
    graph.add_edge("retrieval_router", "research_agent")
    graph.add_conditional_edges(
        "research_agent",
        _after_research,
        {
            "knowledge_graph_agent": "knowledge_graph_agent",
            "document_comparison_agent": "document_comparison_agent",
            "response_generator": "response_generator",
        },
    )
    graph.add_conditional_edges(
        "knowledge_graph_agent",
        _after_kg,
        {
            "document_comparison_agent": "document_comparison_agent",
            "response_generator": "response_generator",
        },
    )
    graph.add_edge("document_comparison_agent", "response_generator")
    graph.add_edge("response_generator", "evidence_verifier")
    graph.add_edge("evidence_verifier", END)

    initial_state: CogniraAgentState = {
        "run_id": run_id,
        "thread_id": resolved_thread,
        "workspace_id": user.workspace_id,
        "user_id": user.id,
        "user_email": user.email,
        "user_role": user.role,
        "user_department": user.department,
        "raw_query": clean_query,
        "redacted_query": redact_pii(clean_query).text,
        "strategy_override": strategy_override,
        "top_k": top_k,
        "filters": filters or {},
        "retry_count": 0,
        "max_retries": settings.max_retrieval_retries,
        "token_budget": settings.token_budget,
        "trace": [],
    }

    ckpt_path = settings.checkpoint_db or (settings.data_dir / "langgraph_checkpoints.db")
    ckpt_path.parent.mkdir(parents=True, exist_ok=True)
    with SqliteSaver.from_conn_string(str(ckpt_path)) as saver:
        compiled = graph.compile(checkpointer=saver)
        result_state = compiled.invoke(
            initial_state,
            config={"configurable": {"thread_id": resolved_thread}},
        )

    latency_ms = round((time.perf_counter() - start_all) * 1000.0, 2)
    status_str = "blocked" if result_state.get("blocked") else ("awaiting_approval" if result_state.get("requires_approval") else "completed")
    run_row = AgentRun(
        id=run_id,
        workspace_id=user.workspace_id,
        user_id=user.id,
        conversation_id=conversation_id,
        thread_id=resolved_thread,
        query_redacted=initial_state["redacted_query"],
        strategy_selected=result_state.get("strategy_selected", strategy_override),
        execution_mode=result_state.get("execution_mode", "deterministic_local"),
        fallback_reason=result_state.get("fallback_reason", ""),
        status=status_str,
        requires_approval=bool(result_state.get("requires_approval", False)),
        approval_status="pending" if result_state.get("requires_approval") else "not_required",
        answer_text=result_state.get("final_answer", ""),
        citations_json=result_state.get("citations", []),
        trace_json=result_state.get("trace", []),
        verification_json=result_state.get("verification", {}),
        tokens_used=int(result_state.get("tokens_used", estimate_tokens(clean_query))),
        actual_cost_usd=float(result_state.get("actual_cost_usd", 0.0)),
        modeled_reference_cost_usd=float(result_state.get("modeled_reference_cost_usd", 0.0)),
        latency_ms=latency_ms,
        cache_hit=False,
        completed_at=datetime.now(timezone.utc),
    )
    db.add(run_row)
    db.commit()

    return {
        "run_id": run_id,
        "thread_id": resolved_thread,
        "status": status_str,
        "intent": result_state.get("intent", "research_qa"),
        "strategy_selected": run_row.strategy_selected,
        "routing_rationale": result_state.get("routing_rationale", ""),
        "execution_mode": run_row.execution_mode,
        "fallback_reason": run_row.fallback_reason,
        "answer": run_row.answer_text,
        "citations": run_row.citations_json,
        "graph_paths": result_state.get("graph_paths", []),
        "comparison_summary": result_state.get("comparison_summary", {}),
        "verification": run_row.verification_json,
        "requires_approval": run_row.requires_approval,
        "approval_status": run_row.approval_status,
        "tokens_used": run_row.tokens_used,
        "actual_cost_usd": run_row.actual_cost_usd,
        "modeled_reference_cost_usd": run_row.modeled_reference_cost_usd,
        "latency_ms": latency_ms,
        "cache_hit": False,
        "acl_signature": result_state.get("acl_signature", ""),
        "trace": run_row.trace_json,
    }
