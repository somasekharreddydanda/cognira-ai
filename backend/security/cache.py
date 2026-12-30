"""Permission-aware exact + semantic query cache with ACL-signature invalidation."""

from __future__ import annotations

import hashlib
import math
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from backend.config import get_settings
from backend.db.models import CacheEntry


def _normalize_query(query: str) -> str:
    return re.sub(r"\s+", " ", query.strip().lower())


def _hash_key(
    workspace_id: str,
    role: str,
    department: str,
    strategy: str,
    acl_signature: str,
    normalized_query: str,
) -> str:
    raw = f"{workspace_id}|{role}|{department}|{strategy}|{acl_signature}|{normalized_query}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _bag_vector(text: str) -> list[float]:
    tokens = re.findall(r"[a-z0-9]{2,}", text.lower())
    # Fixed 64-dim signed hashing projection for lightweight semantic cache comparison.
    vec = [0.0] * 64
    for tok in tokens:
        h = int(hashlib.blake2b(tok.encode("utf-8"), digest_size=8).hexdigest(), 16)
        bucket = h % 64
        sign = 1.0 if ((h >> 6) & 1) == 0 else -1.0
        vec[bucket] += sign
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [round(v / norm, 5) for v in vec]


def _cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    return sum(x * y for x, y in zip(a, b))


def _is_expired(expires_at: datetime, now: datetime) -> bool:
    exp = expires_at if expires_at.tzinfo is not None else expires_at.replace(tzinfo=timezone.utc)
    return exp <= now


def lookup_cache(
    db: Session,
    *,
    workspace_id: str,
    role: str,
    department: str,
    strategy: str,
    acl_signature: str,
    query: str,
    similarity_threshold: float = 0.96,
) -> dict[str, Any] | None:
    now = datetime.now(timezone.utc)
    norm_q = _normalize_query(query)
    exact_key = _hash_key(workspace_id, role, department, strategy, acl_signature, norm_q)

    exact = db.get(CacheEntry, exact_key)
    if exact is not None:
        if not _is_expired(exact.expires_at, now):
            return {**exact.response_json, "cache_match": "exact"}
        db.delete(exact)
        db.commit()

    # Semantic match strictly scoped to identical (workspace, role, department, strategy, acl_signature)
    q_vec = _bag_vector(norm_q)
    candidates = db.scalars(
        select(CacheEntry).where(
            CacheEntry.workspace_id == workspace_id,
            CacheEntry.role == role,
            CacheEntry.department == department,
            CacheEntry.strategy == strategy,
            CacheEntry.acl_signature == acl_signature,
        )
    ).all()
    best_score = 0.0
    best_payload: dict[str, Any] | None = None
    for entry in candidates:
        if _is_expired(entry.expires_at, now):
            continue
        sim = _cosine(q_vec, entry.query_vector_json or [])
        if sim >= similarity_threshold and sim > best_score:
            best_score = sim
            best_payload = entry.response_json
    if best_payload is not None:
        return {**best_payload, "cache_match": "semantic", "cache_similarity": round(best_score, 4)}
    return None


def store_cache(
    db: Session,
    *,
    workspace_id: str,
    role: str,
    department: str,
    strategy: str,
    acl_signature: str,
    query: str,
    response: dict[str, Any],
    ttl_seconds: int | None = None,
) -> str:
    settings = get_settings()
    ttl = ttl_seconds or settings.cache_ttl_seconds
    norm_q = _normalize_query(query)
    key = _hash_key(workspace_id, role, department, strategy, acl_signature, norm_q)
    now = datetime.now(timezone.utc)
    entry = CacheEntry(
        cache_key=key,
        workspace_id=workspace_id,
        role=role,
        department=department,
        strategy=strategy,
        acl_signature=acl_signature,
        query_normalized=norm_q,
        query_vector_json=_bag_vector(norm_q),
        response_json=response,
        created_at=now,
        expires_at=now + timedelta(seconds=ttl),
    )
    db.merge(entry)
    db.commit()
    return key


def invalidate_workspace_cache(db: Session, workspace_id: str) -> int:
    res = db.execute(delete(CacheEntry).where(CacheEntry.workspace_id == workspace_id))
    db.commit()
    return int(res.rowcount or 0)
