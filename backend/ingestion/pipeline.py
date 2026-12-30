"""End-to-end document ingestion, dedup, versioning, retry, and secure deletion pipeline."""

from __future__ import annotations

import hashlib
import re
import time
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from backend.config import get_settings
from backend.db.models import Document, DocumentChunk, ExtractedTable, IngestionJob
from backend.ingestion.chunker import chunk_pages
from backend.ingestion.parser import SUPPORTED_EXTENSIONS, parse_bytes, parse_file
from backend.observability.metrics import INGESTION_DOCS, SECURITY_EVENTS
from backend.security.auth import CurrentUser
from backend.security.cache import invalidate_workspace_cache
from backend.security.injection import scan_prompt_injection
from backend.security.pii import redact_pii
from knowledge.graph_store import index_document_graph, remove_document_graph
from knowledge.openkb_adapter import compile_document_to_wiki, remove_document_from_wiki
from knowledge.pageindex_adapter import build_tree_from_pages


def _safe_filename(name: str) -> str:
    base = Path(name or "document.txt").name
    cleaned = re.sub(r"[^A-Za-z0-9._\-]", "_", base)
    return cleaned or "document.txt"


def _make_summary(text: str, max_chars: int = 380) -> str:
    flat = re.sub(r"#+\s*", "", text)
    flat = re.sub(r"\s+", " ", flat).strip()
    if len(flat) <= max_chars:
        return flat
    cut = flat.rfind(". ", 0, max_chars)
    return flat[: cut + 1] if cut > 100 else flat[:max_chars].rstrip() + "..."


def _compute_sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def ingest_document(
    db: Session,
    *,
    user: CurrentUser,
    filename: str,
    content_bytes: bytes,
    title: str = "",
    doc_category: str = "policy",
    domain_area: str = "banking",
    doc_family_id: str = "",
    effective_date: str = "",
    review_due_date: str = "",
    classification: str = "internal",
    allowed_roles: list[str] | None = None,
    allowed_users: list[str] | None = None,
    department: str = "general",
    metadata: dict[str, Any] | None = None,
    custom_doc_id: str = "",
    mask_pii_content: bool = False,
    skip_wiki_graph: bool = False,
) -> dict[str, Any]:
    """Ingest a document with validation, SHA-256 dedup, versioning, PageIndex, Wiki, and Graph."""
    start = time.perf_counter()
    settings = get_settings()
    safe_name = _safe_filename(filename)
    ext = Path(safe_name).suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise ValueError(f"Unsupported extension '{ext}'. Allowed: {sorted(SUPPORTED_EXTENSIONS)}")
    if not content_bytes:
        raise ValueError("Uploaded file is empty.")
    if len(content_bytes) > settings.max_upload_bytes:
        raise ValueError(f"File exceeds max allowed size ({settings.max_upload_bytes} bytes).")

    sha = _compute_sha256(content_bytes)
    dup = db.scalar(
        select(Document).where(
            Document.workspace_id == user.workspace_id,
            Document.sha256 == sha,
            Document.is_deleted.is_(False),
        )
    )
    if dup is not None and not custom_doc_id:
        return {
            "status": "duplicate",
            "document_id": dup.id,
            "doc_family_id": dup.doc_family_id,
            "version_number": dup.version_number,
            "message": f"Identical content already indexed as '{dup.id}' (v{dup.version_number}).",
        }

    # Resolve version family
    family = doc_family_id or re.sub(r"[^a-z0-9\-]+", "-", Path(safe_name).stem.lower()).strip("-") or uuid.uuid4().hex[:10]
    existing_max = db.scalar(
        select(func.max(Document.version_number)).where(
            Document.workspace_id == user.workspace_id,
            Document.doc_family_id == family,
            Document.is_deleted.is_(False),
        )
    )
    version_num = int(existing_max or 0) + 1

    doc_id = custom_doc_id or f"doc-{family[:28]}-v{version_num}-{uuid.uuid4().hex[:6]}"

    # Persist raw file inside workspace upload folder
    ws_upload_dir = (settings.upload_dir or (settings.data_dir / "uploads")) / user.workspace_id
    ws_upload_dir.mkdir(parents=True, exist_ok=True)
    disk_path = ws_upload_dir / f"{doc_id}{ext}"
    disk_path.write_bytes(content_bytes)

    doc = Document(
        id=doc_id,
        workspace_id=user.workspace_id,
        doc_family_id=family,
        version_number=version_num,
        is_latest=True,
        title=title or Path(safe_name).stem.replace("_", " ").replace("-", " ").title(),
        filename=safe_name,
        file_ext=ext,
        sha256=sha,
        storage_path=str(disk_path),
        size_bytes=len(content_bytes),
        doc_category=doc_category,
        domain_area=domain_area,
        effective_date=effective_date,
        review_due_date=review_due_date,
        classification=classification,
        allowed_roles=allowed_roles if allowed_roles is not None else ["admin", "compliance_analyst", "risk_officer", "viewer"],
        allowed_users=allowed_users or [],
        department=department or user.department,
        status="processing",
        metadata_json=metadata or {},
        uploaded_by=user.id,
    )
    job = IngestionJob(
        id=f"job-{uuid.uuid4().hex[:12]}",
        workspace_id=user.workspace_id,
        document_id=doc_id,
        status="processing",
        stage="parse",
        attempts=1,
    )
    db.add(doc)
    db.add(job)
    db.flush()

    try:
        if ext in {".pdf", ".docx"}:
            parsed = parse_file(disk_path)
        else:
            parsed = parse_bytes(safe_name, content_bytes)

        # Untrusted content screening: prompt-injection check + PII detection
        inj = scan_prompt_injection(parsed.full_text, neutralize=False)
        if inj.flagged:
            SECURITY_EVENTS.labels(event_type="indirect_injection_flagged").inc()
        pii_check = redact_pii(parsed.full_text)
        final_text = pii_check.text if mask_pii_content else parsed.full_text
        if mask_pii_content:
            pages = [{**p, "text": redact_pii(str(p["text"])).text} for p in parsed.pages]
        else:
            pages = parsed.pages

        # Mark previous latest versions in this family as non-latest
        if version_num > 1:
            prev_docs = db.scalars(
                select(Document).where(
                    Document.workspace_id == user.workspace_id,
                    Document.doc_family_id == family,
                    Document.id != doc_id,
                    Document.is_latest.is_(True),
                )
            ).all()
            for pd in prev_docs:
                pd.is_latest = False

        job.stage = "pageindex"
        tree = build_tree_from_pages(
            doc.filename,
            pages,
            doc_description=_make_summary(final_text, 240),
            pdf_path=disk_path if ext == ".pdf" else None,
        )

        job.stage = "chunk"
        chunks = chunk_pages(
            pages,
            chunk_size=settings.chunk_size,
            chunk_overlap=settings.chunk_overlap,
        )

        doc.raw_text = final_text
        doc.summary_text = _make_summary(final_text)
        doc.page_count = parsed.page_count
        doc.pageindex_tree_json = tree
        doc.injection_flagged = inj.flagged
        doc.pii_redacted_count = pii_check.count
        doc.status = "indexed"
        if inj.flagged or parsed.warnings:
            doc.metadata_json = {
                **(doc.metadata_json or {}),
                "injection_rules": inj.matched_rules,
                "warnings": parsed.warnings,
            }

        for ch in chunks:
            db.add(DocumentChunk(
                id=f"{doc_id}:c{ch.chunk_index}",
                workspace_id=user.workspace_id,
                document_id=doc_id,
                chunk_index=ch.chunk_index,
                section_title=ch.section_title,
                page_number=ch.page_number,
                content=ch.content,
                token_count=ch.token_count,
                content_hash=ch.content_hash,
            ))

        for t_idx, tbl in enumerate(parsed.tables):
            db.add(ExtractedTable(
                id=f"{doc_id}:t{t_idx}",
                workspace_id=user.workspace_id,
                document_id=doc_id,
                page_number=tbl.page_number,
                caption=tbl.caption,
                headers_json=tbl.headers,
                rows_json=tbl.rows[:100],
                markdown_text=tbl.markdown_text,
            ))

        db.flush()
        nodes_n, edges_n, wiki_n = 0, 0, 0
        if not skip_wiki_graph:
            job.stage = "wiki_and_graph"
            wiki_pages = compile_document_to_wiki(db, doc)
            wiki_n = len(wiki_pages)
            nodes_n, edges_n = index_document_graph(db, doc)

        duration_ms = round((time.perf_counter() - start) * 1000.0, 2)
        job.status = "completed"
        job.stage = "done"
        job.duration_ms = duration_ms
        job.details_json = {
            "chunks": len(chunks),
            "tables": len(parsed.tables),
            "graph_nodes": nodes_n,
            "graph_edges": edges_n,
            "wiki_pages": wiki_n,
            "warnings": parsed.warnings,
        }
        db.commit()
        invalidate_workspace_cache(db, user.workspace_id)
        INGESTION_DOCS.labels(status="indexed", file_ext=ext).inc()
        return {
            "status": "indexed",
            "document_id": doc_id,
            "job_id": job.id,
            "doc_family_id": family,
            "version_number": version_num,
            "chunks": len(chunks),
            "tables": len(parsed.tables),
            "graph_nodes": nodes_n,
            "graph_edges": edges_n,
            "wiki_pages": wiki_n,
            "injection_flagged": inj.flagged,
            "pii_detected_count": pii_check.count,
            "warnings": parsed.warnings,
            "duration_ms": duration_ms,
        }
    except Exception as exc:
        doc.status = "failed"
        doc.retry_count += 1
        doc.error_message = f"{type(exc).__name__}: {exc}"
        job.status = "failed"
        job.error_message = doc.error_message
        job.duration_ms = round((time.perf_counter() - start) * 1000.0, 2)
        db.commit()
        INGESTION_DOCS.labels(status="failed", file_ext=ext).inc()
        raise


def retry_document_ingestion(db: Session, user: CurrentUser, doc: Document) -> dict[str, Any]:
    path = Path(doc.storage_path)
    if not path.exists():
        raise FileNotFoundError(f"Stored source file missing for document '{doc.id}'.")
    content = path.read_bytes()
    # Wipe partial artifacts before retrying cleanly.
    db.execute(delete(DocumentChunk).where(DocumentChunk.document_id == doc.id))
    db.execute(delete(ExtractedTable).where(ExtractedTable.document_id == doc.id))
    remove_document_graph(db, doc.workspace_id, doc.id)
    remove_document_from_wiki(db, doc.workspace_id, doc.id)
    db.commit()
    # Re-run using existing doc ID metadata
    doc.is_deleted = True
    db.commit()
    return ingest_document(
        db,
        user=user,
        filename=doc.filename,
        content_bytes=content,
        title=doc.title,
        doc_category=doc.doc_category,
        domain_area=doc.domain_area,
        doc_family_id=doc.doc_family_id,
        effective_date=doc.effective_date,
        review_due_date=doc.review_due_date,
        classification=doc.classification,
        allowed_roles=doc.allowed_roles,
        allowed_users=doc.allowed_users,
        department=doc.department,
        metadata=doc.metadata_json,
    )


def delete_document_securely(db: Session, user: CurrentUser, doc: Document) -> dict[str, Any]:
    """Delete document file, chunks, tables, graph edges/orphan nodes, wiki refs, and cache."""
    if doc.storage_path:
        p = Path(doc.storage_path)
        if p.exists():
            # Overwrite small file content with zeros before unlinking (best-effort secure wipe).
            try:
                size = p.stat().st_size
                if size <= 10 * 1024 * 1024:
                    p.write_bytes(b"\x00" * size)
            except OSError:
                pass
            p.unlink(missing_ok=True)
    db.execute(delete(DocumentChunk).where(DocumentChunk.document_id == doc.id))
    db.execute(delete(ExtractedTable).where(ExtractedTable.document_id == doc.id))
    remove_document_graph(db, doc.workspace_id, doc.id)
    remove_document_from_wiki(db, doc.workspace_id, doc.id)
    doc.is_deleted = True
    doc.is_latest = False
    doc.raw_text = ""
    doc.summary_text = ""
    doc.pageindex_tree_json = {}
    doc.storage_path = ""
    doc.status = "deleted"
    db.commit()
    invalidated = invalidate_workspace_cache(db, user.workspace_id)
    return {"status": "deleted", "document_id": doc.id, "cache_entries_invalidated": invalidated}
