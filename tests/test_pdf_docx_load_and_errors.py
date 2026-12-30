"""Tests for PDF/DOCX/HTML parsing, malformed-input error handling, PageIndex bookmarks, and load sanity."""

from __future__ import annotations

import io
import time
from concurrent.futures import ThreadPoolExecutor

import docx
import fitz
import pytest

from backend.db.session import session_scope
from backend.ingestion.pipeline import ingest_document
from backend.security.auth import CurrentUser
from sqlalchemy import select
from backend.db.models import User
from tests.conftest import auth_headers


def _make_pdf_bytes() -> bytes:
    pdf = fitz.open()
    p1 = pdf.new_page()
    p1.insert_text((50, 72), "1. Capital Adequacy\nBasel III requires CET1 ratio of 4.5% minimum.")
    p2 = pdf.new_page()
    p2.insert_text((50, 72), "2. Liquidity Coverage\nLCR threshold is 115% internal minimum.")
    pdf.set_toc([[1, "Capital Adequacy", 1], [1, "Liquidity Coverage", 2]])
    out = pdf.tobytes()
    pdf.close()
    return out


def _make_docx_bytes() -> bytes:
    doc = docx.Document()
    doc.add_heading("PCI-DSS Security SOP", level=1)
    doc.add_paragraph("All stored card PAN values require AES-256 encryption.")
    tbl = doc.add_table(rows=2, cols=2)
    tbl.cell(0, 0).text = "Control"
    tbl.cell(0, 1).text = "Target"
    tbl.cell(1, 0).text = "Key Rotation"
    tbl.cell(1, 1).text = "365 days"
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def test_pdf_bookmark_tree_docx_tables_html_and_error_handling(isolated_env):
    with session_scope() as db:
        u = db.scalar(select(User).where(User.email == "admin@cognira.local"))
        assert u is not None
        admin = CurrentUser(u.id, u.email, u.full_name, u.role, u.workspace_id, u.department)

        # PDF with embedded TOC bookmarks
        pdf_res = ingest_document(
            db, user=admin, filename="basel_policy.pdf",
            content_bytes=_make_pdf_bytes(),
            doc_category="policy", domain_area="banking",
        )
        assert pdf_res["status"] == "indexed"

        # DOCX with heading + table
        docx_res = ingest_document(
            db, user=admin, filename="pci_sop.docx",
            content_bytes=_make_docx_bytes(),
            doc_category="sop", domain_area="payments",
        )
        assert docx_res["status"] == "indexed" and docx_res["tables"] == 1

        # HTML with table
        html_bytes = b"<html><body><h1>Fees</h1><table><tr><th>Tier</th><th>Fee</th></tr><tr><td>Gold</td><td>1.2%</td></tr></table></body></html>"
        html_res = ingest_document(
            db, user=admin, filename="fees.html",
            content_bytes=html_bytes,
            doc_category="financial_report", domain_area="payments",
        )
        assert html_res["status"] == "indexed" and html_res["tables"] == 1

        # Invalid extension & empty payload raise ValueError cleanly
        with pytest.raises(ValueError, match="Unsupported"):
            ingest_document(db, user=admin, filename="malware.exe", content_bytes=b"MZ")
        with pytest.raises(ValueError, match="empty"):
            ingest_document(db, user=admin, filename="empty.txt", content_bytes=b"")


def test_pageindex_upstream_schema_compatibility():
    """Verify Cognira's flatten_tree_nodes accepts real PageIndex output shape."""
    from knowledge.pageindex_adapter import flatten_tree_nodes

    sample_pi_tree = {
        "doc_name": "reg-bi.pdf",
        "doc_description": "Regulation Best Interest sample",
        "structure": [
            {
                "title": "Introduction",
                "node_id": "0001",
                "start_index": 1,
                "end_index": 4,
                "summary": "Scope of broker-dealer obligations.",
                "nodes": [
                    {
                        "title": "Disclosure Obligation",
                        "node_id": "0002",
                        "start_index": 2,
                        "end_index": 3,
                        "summary": "Disclose material conflicts of interest.",
                    }
                ],
            }
        ],
    }
    flat = flatten_tree_nodes(sample_pi_tree, path_prefix="RegBI")
    assert len(flat) == 2
    assert flat[1]["node_id"] == "0002"
    assert "Disclosure Obligation" in flat[1]["path"]


def test_api_concurrent_read_load_sanity(client):
    admin_hdr = auth_headers(client, "admin@cognira.local", "CogniraAdmin!2026")
    client.post(
        "/api/v1/documents/upload",
        headers=admin_hdr,
        files=[("files", ("load.md", b"# Load Policy\nRTO is 2 hours under DORA.", "text/markdown"))],
    )

    def _hit(_i: int) -> int:
        r = client.post("/api/v1/retrieve", headers=admin_hdr, json={"query": "DORA RTO", "strategy": "hybrid"})
        return r.status_code

    t0 = time.perf_counter()
    with ThreadPoolExecutor(max_workers=6) as pool:
        codes = list(pool.map(_hit, range(24)))
    elapsed = time.perf_counter() - t0
    assert all(c == 200 for c in codes)
    assert elapsed < 10.0
