"""Standalone RBAC-enforced MCP server exposing 8 typed Cognira AI tools.

Uses the official ``mcp`` Python SDK v2 ``MCPServer`` API
(``from mcp.server.mcpserver import MCPServer``).
Every tool validates inputs, resolves the caller identity from the configured
user email (or explicit ``user_email`` parameter scoped to active accounts),
enforces workspace/document ACLs, and writes a PII-redacted audit record.
"""

from __future__ import annotations

import json
from typing import Any

from mcp.server.mcpserver import MCPServer
from sqlalchemy import select

from agents.workflow import verify_answer_citations
from backend.db.models import Document, User
from backend.db.session import session_scope
from backend.observability.metrics import MCP_TOOL_CALLS
from backend.security.audit import log_audit_event
from backend.security.auth import CurrentUser, seed_default_workspaces_and_users
from backend.security.rbac import can_access_document, list_authorized_documents as rbac_list_docs
from knowledge.graph_store import query_graph_multihop
from knowledge.intelligence import assert_can_compare, compare_documents, generate_evidence_report
from retrieval.engine import retrieve

mcp_app = MCPServer(
    "cognira-ai",
    instructions="Enterprise BFSI Agentic Knowledge Intelligence tools with RBAC and audit logging.",
)


def _resolve_caller(db, user_email: str) -> CurrentUser:
    seed_default_workspaces_and_users(db)
    row = db.scalar(select(User).where(User.email == user_email.strip().lower(), User.is_active.is_(True)))
    if row is None:
        raise PermissionError(f"Unknown or inactive MCP caller '{user_email}'.")
    return CurrentUser(
        id=row.id,
        email=row.email,
        full_name=row.full_name,
        role=row.role,
        workspace_id=row.workspace_id,
        department=row.department,
    )


def _ok(tool: str, payload: dict[str, Any]) -> str:
    MCP_TOOL_CALLS.labels(tool=tool, outcome="ok").inc()
    return json.dumps({"ok": True, "tool": tool, "data": payload}, indent=2)


def _err(tool: str, exc: Exception) -> str:
    MCP_TOOL_CALLS.labels(tool=tool, outcome="error").inc()
    return json.dumps({"ok": False, "tool": tool, "error_type": type(exc).__name__, "error": str(exc)}, indent=2)


@mcp_app.tool()
def list_authorized_documents(user_email: str = "analyst@cognira.local", doc_category: str = "") -> str:
    """List latest documents the caller is authorized to read in their workspace."""
    try:
        with session_scope() as db:
            user = _resolve_caller(db, user_email)
            docs = rbac_list_docs(db, user, doc_category=doc_category or None)
            items = [
                {
                    "document_id": d.id,
                    "title": d.title,
                    "category": d.doc_category,
                    "domain": d.domain_area,
                    "version": d.version_number,
                    "classification": d.classification,
                    "effective_date": d.effective_date,
                }
                for d in docs
            ]
            log_audit_event(db, user=user, action="mcp.list_authorized_documents", resource_type="workspace", resource_id=user.workspace_id, details={"count": len(items)})
            return _ok("list_authorized_documents", {"workspace_id": user.workspace_id, "count": len(items), "documents": items})
    except Exception as exc:
        return _err("list_authorized_documents", exc)


@mcp_app.tool()
def search_documents(
    query: str,
    user_email: str = "analyst@cognira.local",
    strategy: str = "adaptive",
    top_k: int = 5,
) -> str:
    """Search authorized BFSI documents using adaptive, hybrid, bm25, vector, pageindex, or graphrag."""
    try:
        if not query.strip():
            raise ValueError("query cannot be empty.")
        top_k = max(1, min(15, int(top_k)))
        with session_scope() as db:
            user = _resolve_caller(db, user_email)
            res = retrieve(db, user, query, strategy=strategy, top_k=top_k)
            log_audit_event(db, user=user, action="mcp.search_documents", resource_type="retrieval", details={"strategy": res["strategy_selected"], "hits": len(res["results"])})
            return _ok("search_documents", res)
    except Exception as exc:
        return _err("search_documents", exc)


@mcp_app.tool()
def retrieve_document_section(
    document_id: str,
    page_number: int = 1,
    user_email: str = "analyst@cognira.local",
) -> str:
    """Retrieve a specific page/section from an authorized document with PageIndex tree metadata."""
    try:
        with session_scope() as db:
            user = _resolve_caller(db, user_email)
            doc = db.get(Document, document_id)
            if doc is None or not can_access_document(user, doc):
                raise PermissionError(f"Access denied or document not found: {document_id}")
            from backend.db.models import DocumentChunk
            chunks = list(db.scalars(
                select(DocumentChunk)
                .where(DocumentChunk.document_id == doc.id, DocumentChunk.page_number == max(1, int(page_number)))
                .order_by(DocumentChunk.chunk_index)
            ).all())
            log_audit_event(db, user=user, action="mcp.retrieve_document_section", resource_type="document", resource_id=doc.id, details={"page": page_number})
            return _ok("retrieve_document_section", {
                "document_id": doc.id,
                "title": doc.title,
                "page_number": page_number,
                "chunks": [{"section": c.section_title, "content": c.content} for c in chunks],
                "tree_nodes": (doc.pageindex_tree_json or {}).get("structure", [])[:8],
            })
    except Exception as exc:
        return _err("retrieve_document_section", exc)


@mcp_app.tool()
def search_knowledge_graph(
    query: str,
    max_hops: int = 2,
    user_email: str = "analyst@cognira.local",
) -> str:
    """Run ACL-filtered multi-hop traversal over Cognira's BFSI knowledge graph."""
    try:
        with session_scope() as db:
            user = _resolve_caller(db, user_email)
            res = query_graph_multihop(db, user, query, max_hops=max(1, min(3, int(max_hops))))
            log_audit_event(db, user=user, action="mcp.search_knowledge_graph", resource_type="graph", details={"hops": max_hops, "paths": len(res["paths"])})
            return _ok("search_knowledge_graph", res)
    except Exception as exc:
        return _err("search_knowledge_graph", exc)


@mcp_app.tool()
def compare_document_versions(
    doc_id_a: str,
    doc_id_b: str,
    user_email: str = "analyst@cognira.local",
) -> str:
    """Compare two authorized documents line-by-line and across extracted numeric policy thresholds."""
    try:
        with session_scope() as db:
            user = _resolve_caller(db, user_email)
            doc_a, doc_b = assert_can_compare(user, db.get(Document, doc_id_a), db.get(Document, doc_id_b))
            diff = compare_documents(doc_a, doc_b)
            log_audit_event(db, user=user, action="mcp.compare_document_versions", resource_type="document_pair", resource_id=f"{doc_a.id}:{doc_b.id}")
            return _ok("compare_document_versions", diff)
    except Exception as exc:
        return _err("compare_document_versions", exc)


@mcp_app.tool()
def verify_citations(
    answer_text: str,
    authorized_doc_ids_csv: str,
    user_email: str = "analyst@cognira.local",
) -> str:
    """Verify inline ``[doc_id p.X]`` citations in a draft answer against authorized document IDs."""
    try:
        with session_scope() as db:
            user = _resolve_caller(db, user_email)
            allowed = {d.id for d in rbac_list_docs(db, user, include_non_latest=True)}
            requested = [x.strip() for x in authorized_doc_ids_csv.split(",") if x.strip()]
            evidence = [{"document_id": did} for did in requested if did in allowed]
            ver = verify_answer_citations(answer_text, evidence)
            log_audit_event(db, user=user, action="mcp.verify_citations", resource_type="verification", details={"supported": ver["supported"]})
            return _ok("verify_citations", ver)
    except Exception as exc:
        return _err("verify_citations", exc)


@mcp_app.tool()
def get_document_metadata(
    document_id: str,
    user_email: str = "analyst@cognira.local",
) -> str:
    """Fetch full metadata, classification, version lineage, and flags for an authorized document."""
    try:
        with session_scope() as db:
            user = _resolve_caller(db, user_email)
            doc = db.get(Document, document_id)
            if doc is None or not can_access_document(user, doc):
                raise PermissionError(f"Access denied or document not found: {document_id}")
            log_audit_event(db, user=user, action="mcp.get_document_metadata", resource_type="document", resource_id=doc.id)
            return _ok("get_document_metadata", {
                "document_id": doc.id,
                "doc_family_id": doc.doc_family_id,
                "title": doc.title,
                "version": doc.version_number,
                "is_latest": doc.is_latest,
                "category": doc.doc_category,
                "domain": doc.domain_area,
                "classification": doc.classification,
                "effective_date": doc.effective_date,
                "review_due_date": doc.review_due_date,
                "page_count": doc.page_count,
                "status": doc.status,
                "injection_flagged": doc.injection_flagged,
                "pii_detected_count": doc.pii_redacted_count,
                "sha256": doc.sha256,
            })
    except Exception as exc:
        return _err("get_document_metadata", exc)


@mcp_app.tool()
def generate_research_report(
    topic: str,
    user_email: str = "analyst@cognira.local",
) -> str:
    """Generate a deterministic, evidence-backed compliance research report for authorized sources."""
    try:
        if not topic.strip():
            raise ValueError("topic cannot be empty.")
        with session_scope() as db:
            user = _resolve_caller(db, user_email)
            report = generate_evidence_report(db, user, topic=topic)
            log_audit_event(db, user=user, action="mcp.generate_research_report", resource_type="report", details={"topic": topic, "sources": report["source_count"]})
            return _ok("generate_research_report", report)
    except Exception as exc:
        return _err("generate_research_report", exc)


if __name__ == "__main__":
    mcp_app.run()
