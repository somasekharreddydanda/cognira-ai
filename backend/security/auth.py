"""Password hashing, HMAC-signed JWT tokens, and FastAPI authentication."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from dataclasses import dataclass
from typing import Any

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from backend.config import get_settings
from backend.db.models import User, Workspace
from backend.db.session import get_db

_PBKDF2_ITERATIONS = 120_000
_bearer = HTTPBearer(auto_error=False)


def hash_password(password: str, salt: str | None = None) -> str:
    salt_hex = salt or secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt_hex.encode("utf-8"),
        _PBKDF2_ITERATIONS,
    )
    return f"pbkdf2_sha256${_PBKDF2_ITERATIONS}${salt_hex}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        algo, iters_str, salt_hex, expected_hex = stored_hash.split("$", 3)
        if algo != "pbkdf2_sha256":
            return False
        iters = int(iters_str)
        dk = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            salt_hex.encode("utf-8"),
            iters,
        )
        return hmac.compare_digest(dk.hex(), expected_hex)
    except (ValueError, TypeError):
        return False


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    pad = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + pad)


def create_access_token(user: User, ttl_minutes: int | None = None) -> str:
    settings = get_settings()
    ttl = (ttl_minutes or settings.token_ttl_minutes) * 60
    now = int(time.time())
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "sub": user.id,
        "email": user.email,
        "name": user.full_name,
        "role": user.role,
        "ws": user.workspace_id,
        "dept": user.department,
        "iat": now,
        "exp": now + ttl,
    }
    h = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    p = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{h}.{p}".encode("ascii")
    sig = hmac.new(settings.secret_key.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{h}.{p}.{_b64url_encode(sig)}"


def decode_access_token(token: str) -> dict[str, Any]:
    settings = get_settings()
    parts = token.split(".")
    if len(parts) != 3:
        raise ValueError("Malformed token.")
    h, p, s = parts
    signing_input = f"{h}.{p}".encode("ascii")
    expected = hmac.new(settings.secret_key.encode("utf-8"), signing_input, hashlib.sha256).digest()
    actual = _b64url_decode(s)
    if not hmac.compare_digest(expected, actual):
        raise ValueError("Invalid token signature.")
    payload = json.loads(_b64url_decode(p).decode("utf-8"))
    if int(payload.get("exp", 0)) < int(time.time()):
        raise ValueError("Token expired.")
    return payload


@dataclass(frozen=True)
class CurrentUser:
    id: str
    email: str
    full_name: str
    role: str
    workspace_id: str
    department: str


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> CurrentUser:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required. Provide a valid Bearer token.",
        )
    try:
        payload = decode_access_token(credentials.credentials)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid or expired token: {exc}",
        ) from exc

    user = db.get(User, payload.get("sub"))
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Account is inactive or revoked.",
        )
    return CurrentUser(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=user.role,
        workspace_id=user.workspace_id,
        department=user.department,
    )


def seed_default_workspaces_and_users(db: Session) -> None:
    """Seed two isolated workspaces and four RBAC demo roles (local dev only)."""
    settings = get_settings()
    if not db.get(Workspace, "ws-bfsi-default"):
        db.add(
            Workspace(
                id="ws-bfsi-default",
                name="Apex Financial Services (Synthetic)",
                domain="bfsi",
                description="Primary synthetic BFSI workspace for banking, insurance, payments, and regulatory compliance.",
            )
        )
    if not db.get(Workspace, "ws-retail-isolated"):
        db.add(
            Workspace(
                id="ws-retail-isolated",
                name="Meridian Payments Sandbox (Isolated)",
                domain="payments",
                description="Secondary workspace demonstrating strict tenant isolation across retrieval, graphs, and caches.",
            )
        )
    db.flush()

    if not settings.seed_demo_users:
        db.commit()
        return

    demo_accounts = [
        ("usr-admin", "admin@cognira.local", "Ananya Rao (Admin)", "admin", "ws-bfsi-default", "executive", settings.demo_admin_password),
        ("usr-analyst", "analyst@cognira.local", "Rohan Kulkarni (Compliance)", "compliance_analyst", "ws-bfsi-default", "compliance", settings.demo_analyst_password),
        ("usr-risk", "risk@cognira.local", "Meera Nair (Risk Officer)", "risk_officer", "ws-bfsi-default", "risk", settings.demo_risk_password),
        ("usr-viewer", "viewer@cognira.local", "Vikram Shah (Viewer)", "viewer", "ws-bfsi-default", "operations", settings.demo_viewer_password),
        ("usr-isolated", "sandbox@cognira.local", "Priya Menon (Sandbox Admin)", "admin", "ws-retail-isolated", "payments", settings.demo_admin_password),
    ]
    for uid, email, name, role, ws_id, dept, pwd in demo_accounts:
        if not db.get(User, uid):
            db.add(
                User(
                    id=uid,
                    email=email,
                    full_name=name,
                    role=role,
                    workspace_id=ws_id,
                    department=dept,
                    password_hash=hash_password(pwd),
                    is_active=True,
                )
            )
    db.commit()
