"""Audit logging helper with mandatory PII redaction."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from backend.db.models import AuditLog
from backend.security.auth import CurrentUser
from backend.security.pii import redact_pii


def _sanitize_details(details: dict[str, Any]) -> dict[str, Any]:
    cleaned: dict[str, Any] = {}
    for k, v in details.items():
        if isinstance(v, str):
            cleaned[k] = redact_pii(v).text[:500]
        elif isinstance(v, (int, float, bool)) or v is None:
            cleaned[k] = v
        elif isinstance(v, list):
            cleaned[k] = [redact_pii(str(i)).text[:120] if isinstance(i, str) else i for i in v[:20]]
        else:
            cleaned[k] = redact_pii(str(v)).text[:300]
    return cleaned


def log_audit_event(
    db: Session,
    *,
    user: CurrentUser | None,
    action: str,
    resource_type: str = "",
    resource_id: str = "",
    outcome: str = "ok",
    details: dict[str, Any] | None = None,
    workspace_id: str = "default",
) -> AuditLog:
    row = AuditLog(
        workspace_id=user.workspace_id if user else workspace_id,
        user_id=user.id if user else "anonymous",
        user_role=user.role if user else "anonymous",
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        outcome=outcome,
        details_json=_sanitize_details(details or {}),
    )
    db.add(row)
    db.commit()
    return row
