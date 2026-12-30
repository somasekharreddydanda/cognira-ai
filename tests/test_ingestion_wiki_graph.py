"""Ingestion (multi-format, dedup, versioning, deletion), OpenKB frontmatter, PageIndex, and GraphRAG tests."""

from __future__ import annotations

from sqlalchemy import select

from backend.db.models import Document, DocumentChunk, GraphEdge, User
from backend.db.session import session_scope
from backend.ingestion.pipeline import delete_document_securely, ingest_document
from backend.security.auth import CurrentUser
from knowledge.graph_store import query_graph_multihop
from knowledge.intelligence import check_missing_information, compare_documents, detect_contradictions
from knowledge.openkb_adapter import parse_frontmatter, strip_ghost_wikilinks
from knowledge.pageindex_adapter import build_tree_from_pages, search_tree_nodes


def test_openkb_frontmatter_and_wikilink_hygiene():
    md = '---\ntype: "Summary"\ndescription: "Contains --- dashes safely"\n---\n\nSee [[concepts/lcr]] and [[concepts/ghost-link]].'
    parsed = parse_frontmatter(md)
    assert parsed["type"] == "Summary"
    assert "---" in parsed["description"]
    cleaned, ghosts = strip_ghost_wikilinks(md, {"concepts/lcr"})
    assert "[[concepts/lcr]]" in cleaned
    assert ghosts == ["concepts/ghost-link"]


def test_pageindex_tree_builder_and_search():
    pages = [
        {"page_number": 1, "text": "# 1 Overview\nScope of payment operations.\n## 1.1 Encryption\nPCI-DSS mandates AES-256."},
        {"page_number": 2, "text": "# 2 Liquidity\nBasel III LCR minimum is 115%."},
    ]
    tree = build_tree_from_pages("policy.md", pages)
    assert tree["doc_name"] == "policy.md"
    assert len(tree["structure"]) >= 2
    hits = search_tree_nodes([{"document_id": "d1", "title": "Policy", "tree": tree}], "Basel III LCR", top_k=3)
    assert hits and hits[0]["page_number"] == 2


def test_ingestion_dedup_versioning_contradiction_graph_and_secure_delete(isolated_env):
    with session_scope() as db:
        u = db.scalar(select(User).where(User.email == "admin@cognira.local"))
        assert u is not None
        admin = CurrentUser(u.id, u.email, u.full_name, u.role, u.workspace_id, u.department)

        # CSV table ingestion
        csv_res = ingest_document(
            db, user=admin, filename="ratios.csv",
            content_bytes=b"Metric,Target\nLCR,100%\nNSFR,100%\n",
            doc_category="financial_report", domain_area="banking",
        )
        assert csv_res["status"] == "indexed" and csv_res["tables"] == 1

        # Exact duplicate detection
        dup = ingest_document(
            db, user=admin, filename="ratios_copy.csv",
            content_bytes=b"Metric,Target\nLCR,100%\nNSFR,100%\n",
        )
        assert dup["status"] == "duplicate"

        # Versioning & contradiction detection
        v1 = ingest_document(
            db, user=admin, filename="dr_v1.md", doc_family_id="dr-fam",
            content_bytes=b"# Recovery Policy\nDORA mandates RTO of 2 hours. Owner: SRE. Exception requires CTO review.",
            doc_category="policy", domain_area="compliance", effective_date="2024-01-01",
        )
        v2 = ingest_document(
            db, user=admin, filename="dr_v2.md", doc_family_id="dr-fam",
            content_bytes=b"# Recovery Policy\nDORA mandates RTO of 6 hours. Owner: SRE. Exception requires CTO review.",
            doc_category="policy", domain_area="compliance", effective_date="2026-01-01",
        )
        assert v2["version_number"] == 2
        d1, d2 = db.get(Document, v1["document_id"]), db.get(Document, v2["document_id"])
        assert d1 and d2 and d1.is_latest is False and d2.is_latest is True

        diff = compare_documents(d1, d2)
        assert diff["numeric_changes"]
        contras = detect_contradictions(db, admin, doc_ids=[d1.id, d2.id])
        assert any(c["topic"] == "rto" for c in contras)
        assert check_missing_information(d2)["completeness_score"] >= 0.4

        # GraphRAG multi-hop query
        gq = query_graph_multihop(db, admin, "DORA RTO", max_hops=2)
        assert gq["visited_node_count"] >= 2

        # Secure deletion purges chunks, edges, and flips status
        del_res = delete_document_securely(db, admin, d2)
        assert del_res["status"] == "deleted"
        assert db.query(DocumentChunk).filter(DocumentChunk.document_id == d2.id).count() == 0
        assert db.query(GraphEdge).filter(GraphEdge.document_id == d2.id).count() == 0
