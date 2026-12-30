"""Document intelligence: comparison, contradiction detection, freshness, missing-info, and reports."""

from __future__ import annotations

import difflib
import re
from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from backend.db.models import Document
from backend.security.auth import CurrentUser
from backend.security.rbac import can_access_document, list_authorized_documents

_METRIC_RE = re.compile(
    r"\b(?P<topic>lcr|nsfr|cet1|tier\s*1|rto|rpo|retention|notification|breach\s+notice|chargeback|sla|timeout|penalty|limit|margin|threshold)\b"
    r"[^.\n]{0,60}?"
    r"(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>%|hours?|hrs?|days?|minutes?|mins?|years?|months?|usd|\$|inr|eur|bps)?",
    re.I,
)

_MANDATORY_CHECKLIST: dict[str, list[str]] = {
    "policy": ["effective date", "owner", "review", "exception", "compliance"],
    "sop": ["step", "escalation", "owner", "sla", "verification"],
    "regulatory_circular": ["effective date", "scope", "reporting", "penalty", "threshold"],
    "incident_report": ["severity", "root cause", "timeline", "remediation", "impact"],
    "compliance_manual": ["control", "audit", "evidence", "owner", "frequency"],
}


def compare_documents(doc_a: Document, doc_b: Document) -> dict[str, Any]:
    """Compare two authorized documents line-by-line and across extracted numeric thresholds."""
    lines_a = [ln.strip() for ln in doc_a.raw_text.splitlines() if ln.strip()]
    lines_b = [ln.strip() for ln in doc_b.raw_text.splitlines() if ln.strip()]
    diff_lines = list(
        difflib.unified_diff(
            lines_a[:250],
            lines_b[:250],
            fromfile=f"{doc_a.id} (v{doc_a.version_number})",
            tofile=f"{doc_b.id} (v{doc_b.version_number})",
            lineterm="",
            n=1,
        )
    )
    ratio = round(difflib.SequenceMatcher(None, doc_a.raw_text[:6000], doc_b.raw_text[:6000]).ratio(), 4)
    metrics_a = _extract_metrics(doc_a.raw_text)
    metrics_b = _extract_metrics(doc_b.raw_text)
    numeric_changes: list[dict[str, Any]] = []
    for key in sorted(set(metrics_a) | set(metrics_b)):
        va = metrics_a.get(key)
        vb = metrics_b.get(key)
        if va != vb:
            numeric_changes.append({"topic": key, "doc_a_value": va or "absent", "doc_b_value": vb or "absent"})
    return {
        "doc_a": {"id": doc_a.id, "title": doc_a.title, "version": doc_a.version_number, "effective_date": doc_a.effective_date},
        "doc_b": {"id": doc_b.id, "title": doc_b.title, "version": doc_b.version_number, "effective_date": doc_b.effective_date},
        "similarity_ratio": ratio,
        "added_lines": sum(1 for ln in diff_lines if ln.startswith("+") and not ln.startswith("+++")),
        "removed_lines": sum(1 for ln in diff_lines if ln.startswith("-") and not ln.startswith("---")),
        "numeric_changes": numeric_changes,
        "unified_diff": diff_lines[:160],
    }


def _extract_metrics(text: str) -> dict[str, str]:
    found: dict[str, str] = {}
    for m in _METRIC_RE.finditer(text):
        topic = re.sub(r"\s+", " ", m.group("topic").lower())
        unit = (m.group("unit") or "").lower()
        val = f"{m.group('val')}{unit}"
        if topic not in found and unit:
            found[topic] = val
    return found


def detect_contradictions(db: Session, user: CurrentUser, *, doc_ids: list[str] | None = None) -> list[dict[str, Any]]:
    """Detect conflicting numeric policy requirements across authorized documents."""
    docs = list_authorized_documents(db, user, include_non_latest=True)
    if doc_ids:
        target = set(doc_ids)
        docs = [d for d in docs if d.id in target]

    by_topic: dict[str, list[dict[str, str]]] = {}
    for doc in docs:
        for m in _METRIC_RE.finditer(doc.raw_text):
            unit = (m.group("unit") or "").lower()
            if not unit:
                continue
            topic = re.sub(r"\s+", " ", m.group("topic").lower())
            val_norm = f"{m.group('val')} {unit}"
            start = max(0, m.start() - 40)
            end = min(len(doc.raw_text), m.end() + 80)
            snippet = re.sub(r"\s+", " ", doc.raw_text[start:end]).strip()
            by_topic.setdefault(topic, []).append({
                "document_id": doc.id,
                "document_title": doc.title,
                "doc_family_id": doc.doc_family_id,
                "version": str(doc.version_number),
                "effective_date": doc.effective_date,
                "value": val_norm,
                "unit": unit,
                "numeric": m.group("val"),
                "snippet": snippet,
            })

    contradictions: list[dict[str, Any]] = []
    for topic, entries in by_topic.items():
        # Compare across distinct values sharing the same unit to avoid false positives (e.g. hours vs %).
        by_unit: dict[str, list[dict[str, str]]] = {}
        for item in entries:
            by_unit.setdefault(item["unit"], []).append(item)
        for unit, group in by_unit.items():
            distinct_vals = {g["numeric"] for g in group}
            distinct_docs = {g["document_id"] for g in group}
            if len(distinct_vals) > 1 and len(distinct_docs) > 1:
                sample_by_doc: dict[str, dict[str, str]] = {}
                for g in group:
                    sample_by_doc.setdefault(g["document_id"], g)
                contradictions.append({
                    "topic": topic,
                    "unit": unit,
                    "distinct_values": sorted(distinct_vals),
                    "severity": "high" if topic in {"lcr", "cet1", "rto", "rpo", "breach notice", "notification", "retention"} else "medium",
                    "evidence": list(sample_by_doc.values())[:6],
                })
    contradictions.sort(key=lambda c: (0 if c["severity"] == "high" else 1, c["topic"]))
    return contradictions


def check_freshness(db: Session, user: CurrentUser) -> list[dict[str, Any]]:
    today = date.today().isoformat()
    docs = list_authorized_documents(db, user, include_non_latest=False)
    items: list[dict[str, Any]] = []
    for d in docs:
        status = "current"
        if d.review_due_date and d.review_due_date < today:
            status = "overdue_review"
        elif not d.review_due_date:
            status = "missing_review_date"
        items.append({
            "document_id": d.id,
            "title": d.title,
            "doc_category": d.doc_category,
            "effective_date": d.effective_date,
            "review_due_date": d.review_due_date,
            "freshness_status": status,
        })
    return items


def check_missing_information(doc: Document) -> dict[str, Any]:
    checklist = _MANDATORY_CHECKLIST.get(doc.doc_category, _MANDATORY_CHECKLIST["policy"])
    lower = doc.raw_text.lower()
    present = [term for term in checklist if term in lower]
    missing = [term for term in checklist if term not in lower]
    return {
        "document_id": doc.id,
        "category": doc.doc_category,
        "present_sections": present,
        "missing_sections": missing,
        "completeness_score": round(len(present) / max(1, len(checklist)), 3),
    }


def generate_evidence_report(
    db: Session,
    user: CurrentUser,
    *,
    topic: str,
    doc_ids: list[str] | None = None,
) -> dict[str, Any]:
    docs = list_authorized_documents(db, user, include_non_latest=False)
    if doc_ids:
        wanted = set(doc_ids)
        docs = [d for d in docs if d.id in wanted]
    q_tokens = set(re.findall(r"[a-z0-9]{2,}", topic.lower()))
    matched: list[Document] = []
    for doc in docs:
        hay = (doc.title + " " + doc.raw_text[:2500]).lower()
        if not q_tokens or any(t in hay for t in q_tokens):
            matched.append(doc)
    matched = matched[:8]
    contradictions = detect_contradictions(db, user, doc_ids=[d.id for d in matched])
    sections = [
        {
            "document_id": d.id,
            "title": d.title,
            "category": d.doc_category,
            "version": d.version_number,
            "effective_date": d.effective_date,
            "summary": d.summary_text[:350],
            "missing_info": check_missing_information(d)["missing_sections"],
        }
        for d in matched
    ]
    return {
        "topic": topic,
        "workspace_id": user.workspace_id,
        "generated_for": user.email,
        "source_count": len(matched),
        "execution_mode": "deterministic_local",
        "sections": sections,
        "contradictions_detected": contradictions[:6],
    }


def assert_can_compare(user: CurrentUser, doc_a: Document | None, doc_b: Document | None) -> tuple[Document, Document]:
    if doc_a is None or doc_b is None:
        raise KeyError("One or both documents were not found.")
    if not can_access_document(user, doc_a) or not can_access_document(user, doc_b):
        raise PermissionError("Caller lacks authorization to compare one or both documents.")
    return doc_a, doc_b
