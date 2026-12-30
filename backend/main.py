"""Cognira AI FastAPI application — REST, SSE streaming, Prometheus metrics, and SPA host."""

from __future__ import annotations

import json
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, AsyncIterator

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from agents.workflow import run_agent_workflow
from backend.config import REPO_ROOT, get_settings
from backend.db.models import (
    AgentRun,
    AuditLog,
    Conversation,
    ConversationMessage,
    Document,
    DocumentChunk,
    EvaluationRun,
    ExtractedTable,
    GraphEdge,
    GraphNode,
    IngestionJob,
    User,
    WikiPage,
    Workspace,
)
from backend.db.session import get_db, init_db, session_scope
from backend.ingestion.pipeline import delete_document_securely, ingest_document, retry_document_ingestion
from backend.llm import LLMProvider
from backend.observability.metrics import HTTP_LATENCY_MS, HTTP_REQUESTS, SECURITY_EVENTS, metrics_payload
from backend.observability.tracing import recent_spans, record_span
from backend.security.audit import log_audit_event
from backend.security.auth import (
    CurrentUser,
    create_access_token,
    get_current_user,
    seed_default_workspaces_and_users,
    verify_password,
)
from backend.security.cache import invalidate_workspace_cache, lookup_cache, store_cache
from backend.security.rate_limit import rate_limiter
from backend.security.rbac import (
    authorized_doc_ids,
    can_access_document,
    compute_acl_signature,
    list_authorized_documents,
    require_permission,
)
from knowledge.graph_store import export_subgraph_json, query_graph_multihop
from knowledge.intelligence import (
    assert_can_compare,
    check_freshness,
    check_missing_information,
    compare_documents,
    detect_contradictions,
    generate_evidence_report,
)
from knowledge.openkb_adapter import compile_document_to_wiki, lint_wiki, list_authorized_wiki_pages
from retrieval.engine import invalidate_retrieval_cache, retrieve


# ---------------------------------------------------------------------------
# Pydantic Request Schemas
# ---------------------------------------------------------------------------


class LoginRequest(BaseModel):
    email: str
    password: str


class RetrieveRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    strategy: str = "adaptive"
    top_k: int = Field(default=6, ge=1, le=20)
    filters: dict[str, Any] = Field(default_factory=dict)
    include_non_latest: bool = False


class CompareStrategiesRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    top_k: int = Field(default=5, ge=1, le=12)


class ChatRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    conversation_id: str = ""
    thread_id: str = ""
    strategy: str = "adaptive"
    top_k: int = Field(default=6, ge=1, le=15)
    filters: dict[str, Any] = Field(default_factory=dict)
    use_cache: bool = True
    include_non_latest: bool = False


class ApprovalDecisionRequest(BaseModel):
    decision: str = Field(pattern="^(approved|rejected)$")
    comment: str = ""


class AclUpdateRequest(BaseModel):
    classification: str = "internal"
    allowed_roles: list[str]
    allowed_users: list[str] = Field(default_factory=list)


class CompareDocsRequest(BaseModel):
    doc_id_a: str
    doc_id_b: str


class ReportRequest(BaseModel):
    topic: str = Field(min_length=2, max_length=300)
    doc_ids: list[str] = Field(default_factory=list)


class GraphQueryRequest(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    max_hops: int = Field(default=2, ge=1, le=3)
    top_k: int = Field(default=8, ge=1, le=20)


class SettingsPatchRequest(BaseModel):
    llm_mode: str | None = None
    llm_model: str | None = None
    top_k: int | None = None
    cache_ttl_seconds: int | None = None


class EvalTriggerRequest(BaseModel):
    split: str = "held_out"
    label: str = "Interactive UI Evaluation"
    max_questions: int = Field(default=60, ge=10, le=300)


# ---------------------------------------------------------------------------
# App Factory
# ---------------------------------------------------------------------------


def create_app() -> FastAPI:
    settings = get_settings()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        init_db(settings.database_url)
        with session_scope() as db:
            seed_default_workspaces_and_users(db)
        yield

    app = FastAPI(
        title="Cognira AI API",
        version=settings.version,
        description="Enterprise Agentic Knowledge Intelligence Platform for BFSI operations.",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def _observability_and_ratelimit(request: Request, call_next):
        start = time.perf_counter()
        path = request.url.path
        if path.startswith("/api/") and path != "/api/v1/auth/demo-accounts":
            client_key = request.headers.get("Authorization", "")[-24:] or (request.client.host if request.client else "anon")
            allowed, _remaining = rate_limiter.allow(client_key)
            if not allowed:
                SECURITY_EVENTS.labels(event_type="rate_limit_exceeded").inc()
                return Response(
                    content=json.dumps({"detail": "Rate limit exceeded. Retry shortly."}),
                    status_code=429,
                    media_type="application/json",
                )
        response = await call_next(request)
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        if path.startswith("/api/") or path in {"/health", "/ready"}:
            HTTP_REQUESTS.labels(method=request.method, path=path, status=str(response.status_code)).inc()
            HTTP_LATENCY_MS.labels(method=request.method, path=path).observe(elapsed_ms)
        return response

    # --- Health & Metrics ---
    @app.get("/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "service": "cognira-ai", "version": settings.version}

    @app.get("/ready")
    def ready(db: Session = Depends(get_db)) -> dict[str, Any]:
        doc_count = db.scalar(select(func.count(Document.id))) or 0
        return {"status": "ready", "database": "connected", "documents_total": int(doc_count), "llm": LLMProvider(settings).status()}

    @app.get("/metrics")
    def metrics() -> Response:
        data, content_type = metrics_payload()
        return Response(content=data, media_type=content_type)

    # --- Auth & Workspaces ---
    @app.get("/api/v1/auth/demo-accounts")
    def demo_accounts() -> dict[str, Any]:
        if not settings.seed_demo_users:
            return {"enabled": False, "accounts": []}
        return {
            "enabled": True,
            "note": "Local development demo accounts only. Disable COGNIRA_SEED_DEMO_USERS in production.",
            "accounts": [
                {"email": "admin@cognira.local", "role": "admin", "workspace": "ws-bfsi-default", "label": "Admin (Full Access)"},
                {"email": "analyst@cognira.local", "role": "compliance_analyst", "workspace": "ws-bfsi-default", "label": "Compliance Analyst"},
                {"email": "risk@cognira.local", "role": "risk_officer", "workspace": "ws-bfsi-default", "label": "Risk Officer"},
                {"email": "viewer@cognira.local", "role": "viewer", "workspace": "ws-bfsi-default", "label": "Operations Viewer (Restricted)"},
                {"email": "sandbox@cognira.local", "role": "admin", "workspace": "ws-retail-isolated", "label": "Sandbox Admin (Isolated Workspace)"},
            ],
        }

    @app.post("/api/v1/auth/login")
    def login(body: LoginRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
        user = db.scalar(select(User).where(User.email == body.email.strip().lower(), User.is_active.is_(True)))
        if user is None or not verify_password(body.password, user.password_hash):
            SECURITY_EVENTS.labels(event_type="auth_failed").inc()
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password.")
        token = create_access_token(user)
        ws = db.get(Workspace, user.workspace_id)
        log_audit_event(
            db,
            user=CurrentUser(user.id, user.email, user.full_name, user.role, user.workspace_id, user.department),
            action="auth.login",
            resource_type="user",
            resource_id=user.id,
        )
        return {
            "access_token": token,
            "token_type": "bearer",
            "user": {
                "id": user.id,
                "email": user.email,
                "full_name": user.full_name,
                "role": user.role,
                "workspace_id": user.workspace_id,
                "workspace_name": ws.name if ws else user.workspace_id,
                "department": user.department,
            },
        }

    @app.get("/api/v1/auth/me")
    def me(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
        ws = db.get(Workspace, user.workspace_id)
        return {
            "id": user.id,
            "email": user.email,
            "full_name": user.full_name,
            "role": user.role,
            "workspace_id": user.workspace_id,
            "workspace_name": ws.name if ws else user.workspace_id,
            "department": user.department,
        }

    @app.get("/api/v1/workspaces")
    def list_workspaces(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
        ws = db.get(Workspace, user.workspace_id)
        return {"workspaces": [{"id": ws.id, "name": ws.name, "domain": ws.domain, "description": ws.description}] if ws else []}

    # --- Dashboard ---
    @app.get("/api/v1/dashboard")
    def dashboard(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
        docs = list_authorized_documents(db, user, include_non_latest=True)
        latest_docs = [d for d in docs if d.is_latest]
        auth_ids = {d.id for d in docs}
        chunk_count = 0
        if auth_ids:
            chunk_count = int(db.scalar(select(func.count(DocumentChunk.id)).where(DocumentChunk.document_id.in_(auth_ids))) or 0)
        wiki_pages = list_authorized_wiki_pages(db, user)
        graph_stats = export_subgraph_json(db, user, limit_nodes=20)
        recent_runs = list(db.scalars(
            select(AgentRun).where(AgentRun.workspace_id == user.workspace_id).order_by(desc(AgentRun.created_at)).limit(8)
        ).all())
        if user.role != "admin":
            recent_runs = [r for r in recent_runs if r.user_id == user.id]
        by_cat: dict[str, int] = {}
        by_domain: dict[str, int] = {}
        flagged_inj = 0
        for d in latest_docs:
            by_cat[d.doc_category] = by_cat.get(d.doc_category, 0) + 1
            by_domain[d.domain_area] = by_domain.get(d.domain_area, 0) + 1
            if d.injection_flagged:
                flagged_inj += 1
        latest_eval = db.scalar(select(EvaluationRun).order_by(desc(EvaluationRun.created_at)).limit(1))
        pending_approvals = sum(1 for r in recent_runs if r.approval_status == "pending")
        return {
            "workspace_id": user.workspace_id,
            "role": user.role,
            "counts": {
                "latest_documents": len(latest_docs),
                "total_versions": len(docs),
                "chunks": chunk_count,
                "wiki_pages": len(wiki_pages),
                "graph_nodes": graph_stats["total_nodes"],
                "graph_edges": graph_stats["total_edges"],
                "flagged_injections": flagged_inj,
                "pending_approvals": pending_approvals,
            },
            "by_category": by_cat,
            "by_domain": by_domain,
            "recent_runs": [
                {
                    "id": r.id,
                    "query": r.query_redacted[:120],
                    "strategy": r.strategy_selected,
                    "status": r.status,
                    "execution_mode": r.execution_mode,
                    "latency_ms": r.latency_ms,
                    "cache_hit": r.cache_hit,
                    "created_at": r.created_at.isoformat() if r.created_at else "",
                }
                for r in recent_runs
            ],
            "latest_eval": {
                "id": latest_eval.id,
                "run_label": latest_eval.run_label,
                "gate_status": latest_eval.gate_status,
                "question_count": latest_eval.question_count,
                "per_strategy": latest_eval.per_strategy_json,
            } if latest_eval else None,
            "llm_status": LLMProvider(settings).status(),
        }

    # --- Documents ---
    @app.get("/api/v1/documents")
    def list_docs(
        doc_category: str = Query(""),
        domain_area: str = Query(""),
        search: str = Query(""),
        include_non_latest: bool = Query(False),
        user: CurrentUser = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> dict[str, Any]:
        require_permission(user, "docs:read")
        docs = list_authorized_documents(
            db,
            user,
            include_non_latest=include_non_latest,
            doc_category=doc_category or None,
            domain_area=domain_area or None,
        )
        if search.strip():
            ql = search.strip().lower()
            docs = [d for d in docs if ql in d.title.lower() or ql in d.filename.lower() or ql in d.summary_text.lower()]
        return {
            "count": len(docs),
            "documents": [
                {
                    "id": d.id,
                    "doc_family_id": d.doc_family_id,
                    "version_number": d.version_number,
                    "is_latest": d.is_latest,
                    "title": d.title,
                    "filename": d.filename,
                    "file_ext": d.file_ext,
                    "size_bytes": d.size_bytes,
                    "page_count": d.page_count,
                    "doc_category": d.doc_category,
                    "domain_area": d.domain_area,
                    "classification": d.classification,
                    "allowed_roles": d.allowed_roles,
                    "effective_date": d.effective_date,
                    "review_due_date": d.review_due_date,
                    "status": d.status,
                    "injection_flagged": d.injection_flagged,
                    "pii_redacted_count": d.pii_redacted_count,
                    "summary": d.summary_text[:220],
                    "created_at": d.created_at.isoformat() if d.created_at else "",
                }
                for d in docs
            ],
        }

    @app.post("/api/v1/documents/upload")
    async def upload_documents(
        files: list[UploadFile] = File(...),
        doc_category: str = Form("policy"),
        domain_area: str = Form("banking"),
        classification: str = Form("internal"),
        effective_date: str = Form(""),
        review_due_date: str = Form(""),
        doc_family_id: str = Form(""),
        allowed_roles: str = Form("admin,compliance_analyst,risk_officer,viewer"),
        mask_pii: bool = Form(False),
        user: CurrentUser = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> dict[str, Any]:
        require_permission(user, "docs:write")
        roles_list = [r.strip() for r in allowed_roles.split(",") if r.strip()]
        results: list[dict[str, Any]] = []
        for f in files:
            content = await f.read()
            try:
                res = await run_in_threadpool(
                    ingest_document,
                    db,
                    user=user,
                    filename=f.filename or "document.txt",
                    content_bytes=content,
                    doc_category=doc_category,
                    domain_area=domain_area,
                    classification=classification,
                    effective_date=effective_date,
                    review_due_date=review_due_date,
                    doc_family_id=doc_family_id,
                    allowed_roles=roles_list,
                    mask_pii_content=mask_pii,
                )
                results.append({"filename": f.filename, **res})
                log_audit_event(db, user=user, action="document.upload", resource_type="document", resource_id=str(res.get("document_id", "")), details={"status": res.get("status")})
            except Exception as exc:
                results.append({"filename": f.filename, "status": "error", "error": str(exc)})
        invalidate_retrieval_cache(user.workspace_id)
        return {"uploaded": len(results), "results": results}

    @app.get("/api/v1/documents/{doc_id}")
    def get_doc_detail(doc_id: str, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
        require_permission(user, "docs:read")
        doc = db.get(Document, doc_id)
        if doc is None or not can_access_document(user, doc):
            SECURITY_EVENTS.labels(event_type="authz_deny").inc()
            raise HTTPException(status_code=404, detail="Document not found or access denied.")
        chunks = list(db.scalars(select(DocumentChunk).where(DocumentChunk.document_id == doc.id).order_by(DocumentChunk.chunk_index)).all())
        tables = list(db.scalars(select(ExtractedTable).where(ExtractedTable.document_id == doc.id)).all())
        return {
            "id": doc.id,
            "doc_family_id": doc.doc_family_id,
            "version_number": doc.version_number,
            "is_latest": doc.is_latest,
            "title": doc.title,
            "filename": doc.filename,
            "file_ext": doc.file_ext,
            "sha256": doc.sha256,
            "size_bytes": doc.size_bytes,
            "page_count": doc.page_count,
            "doc_category": doc.doc_category,
            "domain_area": doc.domain_area,
            "classification": doc.classification,
            "allowed_roles": doc.allowed_roles,
            "effective_date": doc.effective_date,
            "review_due_date": doc.review_due_date,
            "status": doc.status,
            "injection_flagged": doc.injection_flagged,
            "pii_redacted_count": doc.pii_redacted_count,
            "metadata": doc.metadata_json,
            "summary": doc.summary_text,
            "raw_text": doc.raw_text[:24000],
            "pageindex_tree": doc.pageindex_tree_json,
            "missing_info": check_missing_information(doc),
            "chunks": [
                {"id": c.id, "index": c.chunk_index, "section": c.section_title, "page": c.page_number, "content": c.content}
                for c in chunks[:40]
            ],
            "tables": [
                {"caption": t.caption, "page": t.page_number, "headers": t.headers_json, "rows": t.rows_json[:20], "markdown": t.markdown_text}
                for t in tables
            ],
        }

    @app.patch("/api/v1/documents/{doc_id}/acl")
    def update_doc_acl(doc_id: str, body: AclUpdateRequest, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
        require_permission(user, "docs:acl")
        doc = db.get(Document, doc_id)
        if doc is None or doc.workspace_id != user.workspace_id or doc.is_deleted:
            raise HTTPException(status_code=404, detail="Document not found.")
        doc.classification = body.classification
        doc.allowed_roles = body.allowed_roles
        doc.allowed_users = body.allowed_users
        doc.updated_at = datetime.now(timezone.utc)
        db.commit()
        invalidate_workspace_cache(db, user.workspace_id)
        invalidate_retrieval_cache(user.workspace_id)
        log_audit_event(db, user=user, action="document.acl_update", resource_type="document", resource_id=doc.id, details={"roles": body.allowed_roles, "classification": body.classification})
        return {"status": "updated", "document_id": doc.id, "allowed_roles": doc.allowed_roles, "classification": doc.classification}

    @app.post("/api/v1/documents/{doc_id}/retry")
    def retry_doc(doc_id: str, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
        require_permission(user, "docs:write")
        doc = db.get(Document, doc_id)
        if doc is None or doc.workspace_id != user.workspace_id or doc.is_deleted:
            raise HTTPException(status_code=404, detail="Document not found.")
        res = retry_document_ingestion(db, user, doc)
        invalidate_retrieval_cache(user.workspace_id)
        return res

    @app.delete("/api/v1/documents/{doc_id}")
    def remove_doc(doc_id: str, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
        require_permission(user, "docs:delete")
        doc = db.get(Document, doc_id)
        if doc is None or doc.workspace_id != user.workspace_id or doc.is_deleted:
            raise HTTPException(status_code=404, detail="Document not found.")
        res = delete_document_securely(db, user, doc)
        invalidate_retrieval_cache(user.workspace_id)
        log_audit_event(db, user=user, action="document.delete", resource_type="document", resource_id=doc_id)
        return res

    @app.get("/api/v1/ingestion/jobs")
    def list_jobs(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
        require_permission(user, "docs:read")
        auth_ids = authorized_doc_ids(db, user)
        rows = list(db.scalars(
            select(IngestionJob).where(IngestionJob.workspace_id == user.workspace_id).order_by(desc(IngestionJob.created_at)).limit(50)
        ).all())
        visible = [j for j in rows if j.document_id in auth_ids or user.role == "admin"]
        return {
            "jobs": [
                {
                    "id": j.id,
                    "document_id": j.document_id,
                    "status": j.status,
                    "stage": j.stage,
                    "attempts": j.attempts,
                    "duration_ms": j.duration_ms,
                    "error_message": j.error_message,
                    "details": j.details_json,
                }
                for j in visible
            ]
        }

    # --- Wiki / Knowledge Base Explorer ---
    @app.get("/api/v1/wiki")
    def get_wiki(page_type: str = Query(""), user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
        require_permission(user, "wiki:read")
        pages = list_authorized_wiki_pages(db, user, page_type=page_type or None)
        return {"count": len(pages), "pages": pages}

    @app.get("/api/v1/wiki/lint")
    def get_wiki_lint(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
        require_permission(user, "wiki:read")
        return lint_wiki(db, user)

    @app.post("/api/v1/wiki/recompile")
    def recompile_wiki(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
        require_permission(user, "wiki:compile")
        docs = list_authorized_documents(db, user, include_non_latest=False)
        count = 0
        for d in docs:
            compile_document_to_wiki(db, d)
            count += 1
        db.commit()
        return {"status": "recompiled", "documents_processed": count}

    # --- Knowledge Graph ---
    @app.get("/api/v1/graph")
    def get_graph(limit_nodes: int = Query(75, ge=10, le=200), user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
        require_permission(user, "graph:read")
        return export_subgraph_json(db, user, limit_nodes=limit_nodes)

    @app.post("/api/v1/graph/query")
    def graph_query(body: GraphQueryRequest, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
        require_permission(user, "graph:read")
        return query_graph_multihop(db, user, body.query, max_hops=body.max_hops, top_k=body.top_k)

    # --- Retrieval & Comparison ---
    @app.post("/api/v1/retrieve")
    def retrieve_endpoint(body: RetrieveRequest, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
        require_permission(user, "query:run")
        with record_span("api.retrieve", {"strategy": body.strategy}):
            return retrieve(
                db,
                user,
                body.query,
                strategy=body.strategy,
                top_k=body.top_k,
                filters=body.filters or None,
                include_non_latest=body.include_non_latest,
            )

    @app.post("/api/v1/retrieve/compare")
    def compare_strategies(body: CompareStrategiesRequest, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
        require_permission(user, "query:run")
        strategies = ["bm25", "vector", "hybrid", "pageindex", "graphrag", "adaptive"]
        comparisons: list[dict[str, Any]] = []
        for st in strategies:
            res = retrieve(db, user, body.query, strategy=st, top_k=body.top_k)
            comparisons.append({
                "strategy": st,
                "strategy_selected": res["strategy_selected"],
                "latency_ms": res["latency_ms"],
                "hit_count": len(res["results"]),
                "fallback_triggered": res["fallback_triggered"],
                "top_results": [
                    {
                        "document_id": r["document_id"],
                        "title": r.get("document_title", r["document_id"]),
                        "page": r.get("page_number", 1),
                        "section": r.get("section_title", ""),
                        "score": r.get("score", 0.0),
                        "snippet": str(r.get("content", ""))[:180],
                    }
                    for r in res["results"]
                ],
            })
        return {"query": body.query, "comparisons": comparisons}

    # --- Chat & LangGraph Agent Workflow ---
    def _execute_chat(db: Session, user: CurrentUser, body: ChatRequest) -> dict[str, Any]:
        auth_docs = list_authorized_documents(db, user, include_non_latest=body.include_non_latest)
        acl_sig = compute_acl_signature(auth_docs)
        conv_id = body.conversation_id or f"conv-{uuid.uuid4().hex[:10]}"
        if not db.get(Conversation, conv_id):
            db.add(Conversation(id=conv_id, workspace_id=user.workspace_id, user_id=user.id, title=body.query[:70]))
            db.commit()

        if body.use_cache:
            cached = lookup_cache(
                db,
                workspace_id=user.workspace_id,
                role=user.role,
                department=user.department,
                strategy=body.strategy,
                acl_signature=acl_sig,
                query=body.query,
            )
            if cached is not None:
                cached["cache_hit"] = True
                cached["conversation_id"] = conv_id
                return cached

        result = run_agent_workflow(
            db,
            user,
            body.query,
            strategy_override=body.strategy,
            top_k=body.top_k,
            filters=body.filters or None,
            thread_id=body.thread_id,
            conversation_id=conv_id,
            include_non_latest=body.include_non_latest,
        )
        result["conversation_id"] = conv_id

        db.add(ConversationMessage(id=f"msg-{uuid.uuid4().hex[:10]}", conversation_id=conv_id, role="user", content=body.query))
        db.add(ConversationMessage(
            id=f"msg-{uuid.uuid4().hex[:10]}",
            conversation_id=conv_id,
            role="assistant",
            content=result["answer"],
            citations_json=result["citations"],
            agent_run_id=result["run_id"],
        ))
        db.commit()

        if body.use_cache and result["status"] == "completed":
            store_cache(
                db,
                workspace_id=user.workspace_id,
                role=user.role,
                department=user.department,
                strategy=body.strategy,
                acl_signature=acl_sig,
                query=body.query,
                response=result,
            )
        log_audit_event(db, user=user, action="agent.chat", resource_type="agent_run", resource_id=result["run_id"], details={"strategy": result["strategy_selected"], "status": result["status"]})
        return result

    @app.post("/api/v1/chat")
    def chat(body: ChatRequest, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
        require_permission(user, "query:run")
        return _execute_chat(db, user, body)

    @app.post("/api/v1/chat/stream")
    async def chat_stream(body: ChatRequest, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)) -> StreamingResponse:
        require_permission(user, "query:run")

        async def _events() -> AsyncIterator[str]:
            yield f"event: status\ndata: {json.dumps({'stage': 'running_langgraph'})}\n\n"
            res = await run_in_threadpool(_execute_chat, db, user, body)
            for step in res.get("trace", []):
                yield f"event: trace\ndata: {json.dumps(step)}\n\n"
            # Stream answer in readable chunks
            answer = res.get("answer", "")
            words = answer.split(" ")
            for i in range(0, len(words), 6):
                chunk = " ".join(words[i : i + 6]) + (" " if i + 6 < len(words) else "")
                yield f"event: delta\ndata: {json.dumps({'text': chunk})}\n\n"
            yield f"event: final\ndata: {json.dumps(res)}\n\n"

        return StreamingResponse(_events(), media_type="text/event-stream")

    @app.get("/api/v1/conversations")
    def list_conversations(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
        rows = list(db.scalars(
            select(Conversation)
            .where(Conversation.workspace_id == user.workspace_id, Conversation.user_id == user.id)
            .order_by(desc(Conversation.updated_at))
            .limit(30)
        ).all())
        return {
            "conversations": [
                {"id": c.id, "title": c.title, "updated_at": c.updated_at.isoformat() if c.updated_at else ""}
                for c in rows
            ]
        }

    @app.get("/api/v1/conversations/{conv_id}")
    def get_conversation(conv_id: str, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
        conv = db.get(Conversation, conv_id)
        if conv is None or conv.workspace_id != user.workspace_id or conv.user_id != user.id:
            raise HTTPException(status_code=404, detail="Conversation not found.")
        msgs = list(db.scalars(
            select(ConversationMessage).where(ConversationMessage.conversation_id == conv.id).order_by(ConversationMessage.created_at)
        ).all())
        return {
            "id": conv.id,
            "title": conv.title,
            "messages": [
                {"id": m.id, "role": m.role, "content": m.content, "citations": m.citations_json, "agent_run_id": m.agent_run_id}
                for m in msgs
            ],
        }

    @app.get("/api/v1/runs")
    def list_runs(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
        stmt = select(AgentRun).where(AgentRun.workspace_id == user.workspace_id).order_by(desc(AgentRun.created_at)).limit(40)
        if user.role != "admin":
            stmt = stmt.where(AgentRun.user_id == user.id)
        rows = list(db.scalars(stmt).all())
        return {
            "runs": [
                {
                    "id": r.id,
                    "thread_id": r.thread_id,
                    "query": r.query_redacted,
                    "strategy": r.strategy_selected,
                    "execution_mode": r.execution_mode,
                    "status": r.status,
                    "approval_status": r.approval_status,
                    "requires_approval": r.requires_approval,
                    "tokens_used": r.tokens_used,
                    "actual_cost_usd": r.actual_cost_usd,
                    "modeled_reference_cost_usd": r.modeled_reference_cost_usd,
                    "latency_ms": r.latency_ms,
                    "verification": r.verification_json,
                    "trace": r.trace_json,
                    "created_at": r.created_at.isoformat() if r.created_at else "",
                }
                for r in rows
            ]
        }

    @app.post("/api/v1/runs/{run_id}/approve")
    def approve_run(run_id: str, body: ApprovalDecisionRequest, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
        require_permission(user, "approvals:decide")
        run = db.get(AgentRun, run_id)
        if run is None or run.workspace_id != user.workspace_id:
            raise HTTPException(status_code=404, detail="Agent run not found.")
        if not run.requires_approval:
            raise HTTPException(status_code=409, detail="This run does not require approval.")
        if run.approval_status != "pending":
            raise HTTPException(status_code=409, detail=f"Approval already decided: {run.approval_status}.")
        run.approval_status = body.decision
        run.status = "completed" if body.decision == "approved" else "rejected"
        db.commit()
        log_audit_event(db, user=user, action=f"approval.{body.decision}", resource_type="agent_run", resource_id=run.id, details={"comment": body.comment})
        return {"run_id": run.id, "approval_status": run.approval_status, "status": run.status}

    # --- Document Intelligence ---
    @app.post("/api/v1/intelligence/compare")
    def intelligence_compare(body: CompareDocsRequest, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
        require_permission(user, "docs:read")
        try:
            doc_a, doc_b = assert_can_compare(user, db.get(Document, body.doc_id_a), db.get(Document, body.doc_id_b))
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        return compare_documents(doc_a, doc_b)

    @app.get("/api/v1/intelligence/contradictions")
    def intelligence_contradictions(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
        require_permission(user, "docs:read")
        items = detect_contradictions(db, user)
        return {"count": len(items), "contradictions": items}

    @app.get("/api/v1/intelligence/freshness")
    def intelligence_freshness(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
        require_permission(user, "docs:read")
        items = check_freshness(db, user)
        return {"count": len(items), "items": items}

    @app.post("/api/v1/intelligence/report")
    def intelligence_report(body: ReportRequest, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
        require_permission(user, "docs:read")
        return generate_evidence_report(db, user, topic=body.topic, doc_ids=body.doc_ids or None)

    # --- Evaluation & Benchmarks ---
    @app.get("/api/v1/evaluation/runs")
    def list_eval_runs(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
        require_permission(user, "eval:read")
        rows = list(db.scalars(select(EvaluationRun).order_by(desc(EvaluationRun.created_at)).limit(20)).all())
        return {
            "runs": [
                {
                    "id": r.id,
                    "run_label": r.run_label,
                    "split_name": r.split_name,
                    "question_count": r.question_count,
                    "document_count": r.document_count,
                    "gate_status": r.gate_status,
                    "summary": r.summary_json,
                    "per_strategy": r.per_strategy_json,
                    "created_at": r.created_at.isoformat() if r.created_at else "",
                }
                for r in rows
            ]
        }

    @app.get("/api/v1/evaluation/benchmarks")
    def get_benchmark_files(user: CurrentUser = Depends(get_current_user)) -> dict[str, Any]:
        require_permission(user, "eval:read")
        bdir = REPO_ROOT / "benchmarks"
        result: dict[str, Any] = {"available": False, "latest": None, "optimization": None}
        latest_path = bdir / "benchmark_results.json"
        opt_path = bdir / "optimization_comparison.json"
        if latest_path.exists():
            result["available"] = True
            result["latest"] = json.loads(latest_path.read_text(encoding="utf-8"))
        if opt_path.exists():
            result["optimization"] = json.loads(opt_path.read_text(encoding="utf-8"))
        return result

    @app.post("/api/v1/evaluation/run")
    def trigger_eval_run(body: EvalTriggerRequest, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
        require_permission(user, "eval:run")
        from evaluation.harness import run_benchmark
        return run_benchmark(
            db,
            user=user,
            split_name=body.split,
            label=body.label,
            max_questions=body.max_questions,
            persist_to_db=True,
        )

    # --- Observability & Audit ---
    @app.get("/api/v1/observability/spans")
    def get_spans(user: CurrentUser = Depends(get_current_user)) -> dict[str, Any]:
        require_permission(user, "metrics:read")
        return {
            "spans": recent_spans(100),
            "integrations": {
                "prometheus": "active (/metrics)",
                "opentelemetry": "active (in-process TracerProvider)",
                "langfuse": "configured" if settings.langfuse_host else "optional_not_configured",
            },
        }

    @app.get("/api/v1/audit")
    def get_audit(limit: int = Query(80, ge=1, le=300), user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
        require_permission(user, "audit:read")
        rows = list(db.scalars(
            select(AuditLog).where(AuditLog.workspace_id == user.workspace_id).order_by(desc(AuditLog.created_at)).limit(limit)
        ).all())
        return {
            "logs": [
                {
                    "id": a.id,
                    "user_id": a.user_id,
                    "role": a.user_role,
                    "action": a.action,
                    "resource_type": a.resource_type,
                    "resource_id": a.resource_id,
                    "outcome": a.outcome,
                    "details": a.details_json,
                    "created_at": a.created_at.isoformat() if a.created_at else "",
                }
                for a in rows
            ]
        }

    # --- Settings ---
    @app.get("/api/v1/settings")
    def get_runtime_settings(user: CurrentUser = Depends(get_current_user)) -> dict[str, Any]:
        return {
            "env": settings.env,
            "llm": LLMProvider(settings).status(),
            "chunk_size": settings.chunk_size,
            "chunk_overlap": settings.chunk_overlap,
            "top_k": settings.top_k,
            "cache_ttl_seconds": settings.cache_ttl_seconds,
            "max_agent_steps": settings.max_agent_steps,
            "token_budget": settings.token_budget,
            "optional_services": {
                "neo4j": "configured" if settings.neo4j_uri else "local_networkx_sqlite",
                "redis": "configured" if settings.redis_url else "in_memory_sliding_window",
                "langfuse": "configured" if settings.langfuse_host else "disabled",
                "postgres_pgvector": "configured" if settings.database_url.startswith("postgres") else "sqlite_local",
            },
            "can_edit": user.role == "admin",
        }

    @app.patch("/api/v1/settings")
    def patch_runtime_settings(body: SettingsPatchRequest, user: CurrentUser = Depends(get_current_user)) -> dict[str, Any]:
        require_permission(user, "settings:write")
        if body.llm_mode in {"deterministic_local", "openai_compatible", "bedrock"}:
            settings.llm_mode = body.llm_mode  # type: ignore[assignment]
        if body.llm_model is not None:
            settings.llm_model = body.llm_model[:120]
        if body.top_k is not None and 1 <= body.top_k <= 20:
            settings.top_k = body.top_k
        if body.cache_ttl_seconds is not None and 10 <= body.cache_ttl_seconds <= 86400:
            settings.cache_ttl_seconds = body.cache_ttl_seconds
        return get_runtime_settings(user)

    # --- Serve Zero-Build Enterprise SPA ---
    frontend_dir = REPO_ROOT / "frontend"
    if frontend_dir.is_dir():
        app.mount("/", StaticFiles(directory=str(frontend_dir), html=True), name="frontend")

    return app


app = create_app()
