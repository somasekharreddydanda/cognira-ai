"""Permission-aware OpenKB-compatible OKF wiki vault compiler and validator.

Attributed format contract: VectifyAI/OpenKB (Apache-2.0, commit ff54396e575ee6feb0113b631a34caa082b441cc).
Fixes OpenKB's enterprise cross-document leakage gap by tagging every wiki page with
``source_doc_ids`` and filtering rendered summaries/concepts/entities dynamically
against the caller's authorized document set.
"""

from __future__ import annotations

import json
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.config import get_settings
from backend.db.models import Document, WikiPage
from backend.security.auth import CurrentUser
from backend.security.rbac import list_authorized_documents

PAGE_CONTENT_DIRS = ("summaries", "concepts", "entities")
_WIKILINK_RE = re.compile(r"\[\[([^\]]+)\]\]")

OKF_AGENTS_MD = """# Cognira AI Wiki Schema (OpenKB OKF-Compatible)

- summaries/ — One page per source document with `source_doc_ids` ACL metadata.
- concepts/ — Cross-document BFSI concepts dynamically filtered by caller ACLs.
- entities/ — Extracted regulatory bodies, payment rails, standards, and products.
- sources/ — Normalized text and PageIndex-compatible JSON trees.
- index.md — Workspace catalog.
- log.md — Append-only operation history.
"""


def _kv_line(key: str, value: str) -> str:
    return f"{key}: {json.dumps(value, ensure_ascii=False)}"


def _list_line(key: str, items: list[str]) -> str:
    return f"{key}: {json.dumps(items, ensure_ascii=False)}"


def build_frontmatter(fields: dict[str, Any]) -> str:
    lines: list[str] = []
    for k, v in fields.items():
        if isinstance(v, list):
            lines.append(_list_line(k, [str(x) for x in v]))
        else:
            lines.append(_kv_line(k, str(v)))
    return "---\n" + "\n".join(lines) + "\n---\n\n"


def split_frontmatter(text: str) -> tuple[str, str] | None:
    """Lossless line-anchored YAML frontmatter split (mirrors OpenKB's safe delimiter check)."""
    if not text.startswith("---"):
        return None
    nl = text.find("\n---", 3)
    if nl == -1:
        return None
    after = text.find("\n", nl + 1)
    if after == -1:
        return text, ""
    return text[: after + 1], text[after + 1 :]


def parse_frontmatter(text: str) -> dict[str, Any]:
    parts = split_frontmatter(text)
    if parts is None:
        return {}
    inner = parts[0][3:]
    close = inner.rfind("\n---")
    if close != -1:
        inner = inner[:close]
    try:
        parsed = yaml.safe_load(inner)
    except yaml.YAMLError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def normalize_slug(raw: str) -> str:
    s = unicodedata.normalize("NFKC", raw).lower().strip()
    s = re.sub(r"[^a-z0-9/_\-\s]", "", s)
    s = s.replace("_", "-").replace(" ", "-")
    parts = [re.sub(r"-+", "-", seg).strip("-") for seg in s.split("/") if seg.strip("-")]
    return "/".join(parts) or "untitled"


def strip_ghost_wikilinks(content: str, known_targets: set[str]) -> tuple[str, list[str]]:
    norm_index = {normalize_slug(t): t for t in known_targets}
    ghosts: list[str] = []

    def _repl(match: re.Match[str]) -> str:
        raw = match.group(1)
        target, alias = (raw.split("|", 1)[0].strip(), raw.split("|", 1)[1].strip()) if "|" in raw else (raw.strip(), None)
        if target in known_targets:
            return match.group(0)
        canonical = norm_index.get(normalize_slug(target))
        if canonical is not None:
            return f"[[{canonical}|{alias}]]" if alias else f"[[{canonical}]]"
        ghosts.append(target)
        return alias or target.rsplit("/", 1)[-1].replace("-", " ")

    return _WIKILINK_RE.sub(_repl, content), ghosts


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


_CONCEPT_KEYWORDS: dict[str, tuple[str, str]] = {
    "liquidity-risk": ("Liquidity Risk & LCR", "Funding stability, HQLA buffers, Liquidity Coverage Ratio, and NSFR requirements."),
    "capital-adequacy": ("Capital Adequacy (Basel III)", "CET1, Tier 1, Tier 2 capital ratios, risk-weighted assets, and conservation buffers."),
    "kyc-aml": ("KYC / AML & Sanctions", "Customer due diligence, beneficial ownership, PEP screening, and suspicious activity reporting."),
    "pci-dss": ("PCI-DSS Payment Security", "Cardholder data encryption, tokenization, key rotation, and network segmentation."),
    "operational-resilience": ("Operational Resilience & DR", "RTO/RPO recovery targets, failover testing, DORA, and critical vendor oversight."),
    "incident-response": ("Incident Response & Escalation", "Severity tiers, breach notification SLAs, containment playbooks, and root-cause analysis."),
    "fraud-chargebacks": ("Fraud & Chargeback Operations", "Velocity rules, dispute windows, representment evidence, and provisional credit policies."),
    "model-risk-governance": ("AI & Model Risk Governance", "Model inventory, validation gates, hallucination controls, and human-in-the-loop oversight."),
    "claims-underwriting": ("Insurance Claims & Underwriting", "Loss ratios, reserving, settlement SLAs, exclusions, and policyholder disclosures."),
    "settlement-reconciliation": ("Clearing & Settlement Controls", "T+1/T+0 settlement cycles, Nostro/Vostro reconciliation, and exception aging."),
}

_ENTITY_PATTERNS: list[tuple[str, str, str]] = [
    ("basel-committee", "Basel Committee (BCBS)", "organization"),
    ("rbi", "Reserve Bank of India (RBI)", "organization"),
    ("fed", "Federal Reserve", "organization"),
    ("occ", "OCC", "organization"),
    ("pci-ssc", "PCI SSC", "organization"),
    ("iso-20022", "ISO 20022", "standard"),
    ("swift", "SWIFT", "network"),
    ("sepa", "SEPA", "network"),
    ("upi", "UPI", "network"),
    ("fednow", "FedNow", "network"),
    ("ach", "ACH", "network"),
    ("gdpr", "GDPR", "regulation"),
    ("dora", "DORA", "regulation"),
    ("sox", "Sarbanes-Oxley (SOX)", "regulation"),
    ("basel-iii", "Basel III", "regulation"),
    ("psd2", "PSD2", "regulation"),
    ("fatf", "FATF", "organization"),
]


def _extract_concepts(text: str) -> list[str]:
    lower = text.lower()
    matched: list[str] = []
    checks = {
        "liquidity-risk": ("liquidity", "lcr", "nsfr", "hqla"),
        "capital-adequacy": ("cet1", "tier 1", "capital adequacy", "rwa", "basel iii"),
        "kyc-aml": ("kyc", "aml", "sanctions", "suspicious activity", "sar ", "beneficial owner"),
        "pci-dss": ("pci-dss", "pci dss", "cardholder", "tokenization", "pan "),
        "operational-resilience": ("rto", "rpo", "failover", "dora", "disaster recovery", "resilience"),
        "incident-response": ("incident", "sev-1", "sev1", "breach notification", "escalation"),
        "fraud-chargebacks": ("chargeback", "fraud", "dispute", "representment"),
        "model-risk-governance": ("model risk", "sr 11-7", "hallucination", "guardrail", "llm"),
        "claims-underwriting": ("underwriting", "claim", "loss ratio", "policyholder", "reserve"),
        "settlement-reconciliation": ("settlement", "reconciliation", "nostro", "t+1", "t+0"),
    }
    for slug, words in checks.items():
        if any(w in lower for w in words):
            matched.append(slug)
    return matched


def _extract_entities(text: str) -> list[tuple[str, str, str]]:
    lower = text.lower()
    found: list[tuple[str, str, str]] = []
    for slug, label, subtype in _ENTITY_PATTERNS:
        token = slug.replace("-", " ")
        if re.search(rf"\b{re.escape(token)}\b", lower) or re.search(rf"\b{re.escape(slug)}\b", lower):
            found.append((slug, label, subtype))
    return found


def compile_document_to_wiki(db: Session, doc: Document) -> list[WikiPage]:
    """Compile a document into OpenKB-compatible, source-ACL-tracked wiki pages."""
    settings = get_settings()
    wiki_root = (settings.wiki_dir or (settings.data_dir / "wiki")) / doc.workspace_id
    for sub in PAGE_CONTENT_DIRS + ("sources", "explorations", "reports"):
        (wiki_root / sub).mkdir(parents=True, exist_ok=True)
    if not (wiki_root / "AGENTS.md").exists():
        _atomic_write(wiki_root / "AGENTS.md", OKF_AGENTS_MD)

    doc_slug = normalize_slug(f"summaries/{doc.id}")
    concepts = _extract_concepts(doc.raw_text)
    entities = _extract_entities(doc.raw_text)
    concept_links = [f"concepts/{c}" for c in concepts]
    entity_links = [f"entities/{e[0]}" for e in entities]
    summary_body = (
        f"# {doc.title}\n\n"
        f"- **Category:** {doc.doc_category} | **Domain:** {doc.domain_area} | **Version:** v{doc.version_number}\n"
        f"- **Effective:** {doc.effective_date or 'unspecified'} | **Classification:** {doc.classification}\n\n"
        f"## Summary\n{doc.summary_text}\n\n"
        + (
            "## Related Concepts\n" + "\n".join(f"- [[{lnk}]]" for lnk in concept_links) + "\n\n"
            if concept_links else ""
        )
        + (
            "## Referenced Entities\n" + "\n".join(f"- [[{lnk}]]" for lnk in entity_links) + "\n"
            if entity_links else ""
        )
    )
    summary_fm = build_frontmatter({
        "type": "Summary",
        "description": (doc.summary_text[:180] or doc.title),
        "doc_type": "pageindex" if doc.page_count >= 5 else "short",
        "source_doc_ids": [doc.id],
        "full_text": f"sources/{doc.id}.json",
    })
    _atomic_write(wiki_root / "sources" / f"{doc.id}.json", json.dumps(doc.pageindex_tree_json or {}, indent=2))
    _atomic_write(wiki_root / "summaries" / f"{doc.id}.md", summary_fm + summary_body)

    touched: list[WikiPage] = []
    sum_page = _upsert_wiki_page(
        db,
        workspace_id=doc.workspace_id,
        slug=doc_slug,
        page_type="summary",
        title=doc.title,
        description=(doc.summary_text[:300] or doc.title),
        content_md=summary_body,
        source_doc_ids=[doc.id],
        wikilinks=concept_links + entity_links,
    )
    touched.append(sum_page)

    for c_slug in concepts:
        title, desc = _CONCEPT_KEYWORDS[c_slug]
        full_slug = f"concepts/{c_slug}"
        existing = db.scalar(
            select(WikiPage).where(WikiPage.workspace_id == doc.workspace_id, WikiPage.slug == full_slug)
        )
        doc_ids = sorted(set((existing.source_doc_ids if existing else []) + [doc.id]))
        links = sorted(set((existing.wikilinks if existing else []) + [doc_slug]))
        content = (
            f"# {title}\n\n{desc}\n\n"
            f"## Linked Sources ({len(doc_ids)})\n"
            + "\n".join(f"- [[{s}]]" for s in links if s.startswith("summaries/"))
        )
        page = _upsert_wiki_page(
            db,
            workspace_id=doc.workspace_id,
            slug=full_slug,
            page_type="concept",
            title=title,
            description=desc,
            content_md=content,
            source_doc_ids=doc_ids,
            wikilinks=links,
        )
        fm = build_frontmatter({"type": "Concept", "description": desc, "source_doc_ids": doc_ids})
        _atomic_write(wiki_root / "concepts" / f"{c_slug}.md", fm + content)
        touched.append(page)

    for e_slug, e_label, subtype in entities:
        full_slug = f"entities/{e_slug}"
        existing = db.scalar(
            select(WikiPage).where(WikiPage.workspace_id == doc.workspace_id, WikiPage.slug == full_slug)
        )
        doc_ids = sorted(set((existing.source_doc_ids if existing else []) + [doc.id]))
        links = sorted(set((existing.wikilinks if existing else []) + [doc_slug]))
        desc = f"{subtype.title()} referenced across workspace regulatory and policy documents."
        content = (
            f"# {e_label}\n\n**Type:** {subtype.title()}\n\n"
            f"## Linked Sources ({len(doc_ids)})\n"
            + "\n".join(f"- [[{s}]]" for s in links if s.startswith("summaries/"))
        )
        page = _upsert_wiki_page(
            db,
            workspace_id=doc.workspace_id,
            slug=full_slug,
            page_type="entity",
            title=e_label,
            description=desc,
            content_md=content,
            source_doc_ids=doc_ids,
            wikilinks=links,
            entity_subtype=subtype,
        )
        fm = build_frontmatter({"type": subtype.title(), "description": desc, "source_doc_ids": doc_ids})
        _atomic_write(wiki_root / "entities" / f"{e_slug}.md", fm + content)
        touched.append(page)

    _append_log(wiki_root, "ingest", f"{doc.id} v{doc.version_number} ({doc.title})")
    _rebuild_index_md(db, doc.workspace_id, wiki_root)
    return touched


def remove_document_from_wiki(db: Session, workspace_id: str, doc_id: str) -> None:
    """Remove doc references from all wiki pages and delete orphaned summary/source files."""
    settings = get_settings()
    wiki_root = (settings.wiki_dir or (settings.data_dir / "wiki")) / workspace_id
    pages = list(db.scalars(select(WikiPage).where(WikiPage.workspace_id == workspace_id)).all())
    doc_slug = normalize_slug(f"summaries/{doc_id}")
    for page in pages:
        if doc_id not in (page.source_doc_ids or []):
            continue
        remaining = [d for d in page.source_doc_ids if d != doc_id]
        if page.page_type == "summary" or not remaining:
            db.delete(page)
            md_file = wiki_root / f"{page.slug}.md"
            if md_file.exists():
                md_file.unlink(missing_ok=True)
        else:
            page.source_doc_ids = remaining
            page.wikilinks = [lnk for lnk in (page.wikilinks or []) if lnk != doc_slug]
            page.content_md = "\n".join(
                line for line in page.content_md.splitlines() if f"[[{doc_slug}]]" not in line
            )
    src_json = wiki_root / "sources" / f"{doc_id}.json"
    if src_json.exists():
        src_json.unlink(missing_ok=True)
    db.flush()
    _append_log(wiki_root, "delete", doc_id)
    _rebuild_index_md(db, workspace_id, wiki_root)


def list_authorized_wiki_pages(
    db: Session,
    user: CurrentUser,
    *,
    page_type: str | None = None,
) -> list[dict[str, Any]]:
    """Dynamically filter wiki pages AND strip unauthorized [[summaries/...]] backlinks."""
    auth_docs = {d.id for d in list_authorized_documents(db, user, include_non_latest=True)}
    stmt = select(WikiPage).where(WikiPage.workspace_id == user.workspace_id)
    if page_type:
        stmt = stmt.where(WikiPage.page_type == page_type)
    rows = list(db.scalars(stmt.order_by(WikiPage.page_type, WikiPage.title)).all())

    results: list[dict[str, Any]] = []
    auth_summary_slugs = {normalize_slug(f"summaries/{did}") for did in auth_docs}
    for row in rows:
        visible_sources = [did for did in (row.source_doc_ids or []) if did in auth_docs]
        if not visible_sources:
            continue
        # Remove references to unauthorized documents so restricted doc titles/IDs never leak.
        safe_links = [
            lnk for lnk in (row.wikilinks or [])
            if not lnk.startswith("summaries/") or lnk in auth_summary_slugs
        ]
        safe_lines = [
            line for line in row.content_md.splitlines()
            if not any(
                (m.startswith("summaries/") and m not in auth_summary_slugs)
                for m in _WIKILINK_RE.findall(line)
            )
        ]
        results.append({
            "slug": row.slug,
            "page_type": row.page_type,
            "title": row.title,
            "description": row.description,
            "content_md": "\n".join(safe_lines),
            "source_doc_ids": visible_sources,
            "wikilinks": safe_links,
            "entity_subtype": row.entity_subtype,
            "updated_at": row.updated_at.isoformat() if row.updated_at else "",
        })
    return results


def lint_wiki(db: Session, user: CurrentUser) -> dict[str, Any]:
    pages = list_authorized_wiki_pages(db, user)
    known = {p["slug"] for p in pages}
    broken: list[dict[str, str]] = []
    orphans: list[str] = []
    incoming: dict[str, int] = {p["slug"]: 0 for p in pages}
    for page in pages:
        for link in page["wikilinks"]:
            target = link.split("|")[0].strip()
            if target not in known:
                broken.append({"source": page["slug"], "target": target})
            else:
                incoming[target] = incoming.get(target, 0) + 1
    for page in pages:
        if incoming.get(page["slug"], 0) == 0 and not page["wikilinks"]:
            orphans.append(page["slug"])
    return {
        "page_count": len(pages),
        "broken_links": broken,
        "orphan_pages": orphans,
        "status": "healthy" if not broken else "warnings",
    }


def _upsert_wiki_page(
    db: Session,
    *,
    workspace_id: str,
    slug: str,
    page_type: str,
    title: str,
    description: str,
    content_md: str,
    source_doc_ids: list[str],
    wikilinks: list[str],
    entity_subtype: str = "",
) -> WikiPage:
    existing = db.scalar(
        select(WikiPage).where(WikiPage.workspace_id == workspace_id, WikiPage.slug == slug)
    )
    if existing:
        existing.title = title
        existing.description = description
        existing.content_md = content_md
        existing.source_doc_ids = source_doc_ids
        existing.wikilinks = wikilinks
        existing.entity_subtype = entity_subtype
        existing.updated_at = datetime.now(timezone.utc)
        db.flush()
        return existing
    page = WikiPage(
        id=f"{workspace_id}:{slug}",
        workspace_id=workspace_id,
        slug=slug,
        page_type=page_type,
        title=title,
        description=description,
        content_md=content_md,
        source_doc_ids=source_doc_ids,
        wikilinks=wikilinks,
        entity_subtype=entity_subtype,
    )
    db.add(page)
    db.flush()
    return page


def _append_log(wiki_root: Path, operation: str, description: str) -> None:
    log_path = wiki_root / "log.md"
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    entry = f"## [{ts}] {operation} | {description}\n"
    existing = log_path.read_text(encoding="utf-8") if log_path.exists() else "# Wiki Operation Log\n\n"
    _atomic_write(log_path, existing + entry)


def _rebuild_index_md(db: Session, workspace_id: str, wiki_root: Path) -> None:
    pages = list(db.scalars(select(WikiPage).where(WikiPage.workspace_id == workspace_id).order_by(WikiPage.slug)).all())
    lines = ["# Knowledge Base Index", ""]
    for heading, ptype in [("Documents", "summary"), ("Concepts", "concept"), ("Entities", "entity")]:
        lines.append(f"## {heading}")
        for p in pages:
            if p.page_type == ptype:
                lines.append(f"- [[{p.slug}]] — {p.description[:120]}")
        lines.append("")
    _atomic_write(wiki_root / "index.md", "\n".join(lines))
