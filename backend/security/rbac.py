"""Role-based access control, workspace isolation, and document-level ACLs."""

from __future__ import annotations

import hashlib
from typing import Iterable

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.db.models import Document
from backend.security.auth import CurrentUser

VALID_ROLES = ("admin", "compliance_analyst", "risk_officer", "viewer")

ROLE_PERMISSIONS: dict[str, frozenset[str]] = {
    "admin": frozenset({
        "docs:read", "docs:write", "docs:delete", "docs:acl",
        "query:run", "graph:read", "wiki:read", "wiki:compile",
        "eval:run", "eval:read", "audit:read", "approvals:decide",
        "settings:write", "metrics:read",
    }),
    "compliance_analyst": frozenset({
        "docs:read", "docs:write", "query:run", "graph:read",
        "wiki:read", "wiki:compile", "eval:read", "approvals:decide",
        "metrics:read",
    }),
    "risk_officer": frozenset({
        "docs:read", "query:run", "graph:read", "wiki:read",
        "eval:read", "approvals:decide", "metrics:read",
    }),
    "viewer": frozenset({
        "docs:read", "query:run", "graph:read", "wiki:read",
    }),
}


def has_permission(user: CurrentUser, permission: str) -> bool:
    return permission in ROLE_PERMISSIONS.get(user.role, frozenset())


def require_permission(user: CurrentUser, permission: str) -> None:
    if not has_permission(user, permission):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Role '{user.role}' lacks permission '{permission}'.",
        )


def can_access_document(user: CurrentUser, doc: Document) -> bool:
    """Single source of truth for workspace + RBAC + document-level authorization."""
    if doc.is_deleted:
        return False
    if doc.workspace_id != user.workspace_id:
        return False
    if user.role == "admin":
        return True
    allowed_roles = doc.allowed_roles or []
    allowed_users = doc.allowed_users or []
    if user.id in allowed_users or user.email in allowed_users:
        return True
    return user.role in allowed_roles


def list_authorized_documents(
    db: Session,
    user: CurrentUser,
    *,
    include_non_latest: bool = False,
    doc_category: str | None = None,
    domain_area: str | None = None,
) -> list[Document]:
    stmt = select(Document).where(
        Document.workspace_id == user.workspace_id,
        Document.is_deleted.is_(False),
    )
    if not include_non_latest:
        stmt = stmt.where(Document.is_latest.is_(True))
    if doc_category:
        stmt = stmt.where(Document.doc_category == doc_category)
    if domain_area:
        stmt = stmt.where(Document.domain_area == domain_area)
    docs = list(db.scalars(stmt.order_by(Document.updated_at.desc())).all())
    return [doc for doc in docs if can_access_document(user, doc)]


def authorized_doc_ids(db: Session, user: CurrentUser, *, include_non_latest: bool = True) -> set[str]:
    return {d.id for d in list_authorized_documents(db, user, include_non_latest=include_non_latest)}


def compute_acl_signature(docs: Iterable[Document]) -> str:
    """Deterministic fingerprint of the caller's visible corpus & versions.

    Used in semantic cache keys so any upload, version bump, deletion, or ACL
    revocation immediately busts stale cached responses for affected callers.
    """
    tokens = sorted(
        f"{d.id}:v{d.version_number}:{int(d.updated_at.timestamp()) if d.updated_at else 0}"
        for d in docs
    )
    digest = hashlib.sha256("|".join(tokens).encode("utf-8")).hexdigest()
    return digest[:24]
