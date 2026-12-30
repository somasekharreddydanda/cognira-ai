"""Seed the local SQLite database with the synthetic BFSI corpus and run measured benchmarks."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from sqlalchemy import select

from backend.config import get_settings
from backend.db.models import Document, User
from backend.db.session import init_db, session_scope
from backend.ingestion.pipeline import ingest_document
from backend.security.auth import CurrentUser, seed_default_workspaces_and_users
from backend.security.cache import lookup_cache, store_cache
from backend.security.rbac import compute_acl_signature, list_authorized_documents
from datasets.generate_bfsi_corpus import CORPUS_DIR, MANIFEST_PATH, generate_all
from evaluation.harness import run_benchmark
from retrieval.engine import invalidate_retrieval_cache, retrieve


def seed_workspace() -> dict[str, int]:
    if not MANIFEST_PATH.exists():
        generate_all()
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    settings = get_settings()
    init_db(settings.database_url)

    indexed = 0
    skipped = 0
    with session_scope() as db:
        seed_default_workspaces_and_users(db)
        admin_row = db.scalar(select(User).where(User.email == "admin@cognira.local"))
        assert admin_row is not None
        admin = CurrentUser(
            admin_row.id,
            admin_row.email,
            admin_row.full_name,
            admin_row.role,
            admin_row.workspace_id,
            admin_row.department,
        )

        # Also seed one isolated document inside the secondary workspace for tenant isolation demos
        iso_row = db.scalar(select(User).where(User.email == "sandbox@cognira.local"))
        if iso_row is not None and db.get(Document, "meridian-sandbox-001") is None:
            iso_user = CurrentUser(iso_row.id, iso_row.email, iso_row.full_name, iso_row.role, iso_row.workspace_id, iso_row.department)
            ingest_document(
                db,
                user=iso_user,
                filename="meridian_settlement_secret.md",
                content_bytes=(
                    b"# Meridian Sandbox Secret Policy\n"
                    b"Internal Meridian-only token code: MERIDIAN-ALPHA-9921. "
                    b"Settlement window is T+0 within 15 minutes. Never visible to Apex workspace users."
                ),
                title="Meridian Isolated Settlement Policy",
                doc_category="policy",
                domain_area="payments",
                classification="confidential",
                allowed_roles=["admin"],
                custom_doc_id="meridian-sandbox-001",
            )

        for entry in manifest["documents"]:
            doc_id = entry["doc_id"]
            if db.get(Document, doc_id) is not None:
                skipped += 1
                continue
            fpath = CORPUS_DIR / entry["filename"]
            content = fpath.read_bytes()
            ingest_document(
                db,
                user=admin,
                filename=entry["filename"],
                content_bytes=content,
                title=entry["title"],
                doc_category=entry["doc_category"],
                domain_area=entry["domain_area"],
                doc_family_id=entry["doc_family_id"],
                effective_date=entry["effective_date"],
                review_due_date=entry["review_due_date"],
                classification=entry["classification"],
                allowed_roles=entry["allowed_roles"],
                custom_doc_id=doc_id,
            )
            indexed += 1
    invalidate_retrieval_cache()
    return {"indexed": indexed, "skipped": skipped}


def measure_optimizations() -> dict[str, object]:
    """Measure real cold-index vs warm-index vs permission-aware cache latency (no invented gains)."""
    sample_queries = [
        "What is the internal minimum LCR threshold in Basel III LCR Policy v2?",
        "Compare RTO and RPO values across DORA and Legacy DR runbook.",
        "Which encryption standard does PCI-DSS v4.0 require for cardholder PAN?",
        "What replaces MT103 in SWIFT ISO 20022?",
        "What is the AI Model Risk Governance Recall@5 acceptance threshold?",
    ]
    with session_scope() as db:
        admin_row = db.scalar(select(User).where(User.email == "admin@cognira.local"))
        assert admin_row is not None
        admin = CurrentUser(admin_row.id, admin_row.email, admin_row.full_name, admin_row.role, admin_row.workspace_id, admin_row.department)
        auth_docs = list_authorized_documents(db, admin, include_non_latest=True)
        acl_sig = compute_acl_signature(auth_docs)

        # 1. Cold index build + hybrid query
        cold_lat: list[float] = []
        for q in sample_queries:
            invalidate_retrieval_cache(admin.workspace_id)
            t0 = time.perf_counter()
            retrieve(db, admin, q, strategy="hybrid", top_k=6, include_non_latest=True)
            cold_lat.append((time.perf_counter() - t0) * 1000.0)

        # 2. Warm in-memory BM25 + SVD vector index
        warm_lat: list[float] = []
        for q in sample_queries:
            t0 = time.perf_counter()
            res = retrieve(db, admin, q, strategy="hybrid", top_k=6, include_non_latest=True)
            warm_lat.append((time.perf_counter() - t0) * 1000.0)
            store_cache(
                db,
                workspace_id=admin.workspace_id,
                role=admin.role,
                department=admin.department,
                strategy="hybrid",
                acl_signature=acl_sig,
                query=q,
                response={"strategy": "hybrid", "results_count": len(res["results"])},
            )

        # 3. Permission-aware cache hit
        cache_lat: list[float] = []
        hits = 0
        for q in sample_queries:
            t0 = time.perf_counter()
            hit = lookup_cache(
                db,
                workspace_id=admin.workspace_id,
                role=admin.role,
                department=admin.department,
                strategy="hybrid",
                acl_signature=acl_sig,
                query=q,
            )
            cache_lat.append((time.perf_counter() - t0) * 1000.0)
            if hit is not None:
                hits += 1

    avg_cold = round(sum(cold_lat) / len(cold_lat), 2)
    avg_warm = round(sum(warm_lat) / len(warm_lat), 2)
    avg_cache = round(sum(cache_lat) / len(cache_lat), 2)
    payload = {
        "measurement_type": "real_local_cpu_timing",
        "sample_query_count": len(sample_queries),
        "cold_index_avg_ms": avg_cold,
        "warm_index_avg_ms": avg_warm,
        "permission_cache_hit_avg_ms": avg_cache,
        "cache_hit_rate": round(hits / len(sample_queries), 3),
        "warm_vs_cold_speedup_x": round(avg_cold / max(0.01, avg_warm), 2),
        "cache_vs_cold_speedup_x": round(avg_cold / max(0.01, avg_cache), 2),
    }
    bdir = REPO_ROOT / "benchmarks"
    bdir.mkdir(parents=True, exist_ok=True)
    (bdir / "optimization_comparison.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


def main() -> None:
    print("Step 1: Seeding synthetic BFSI corpus...")
    t0 = time.perf_counter()
    counts = seed_workspace()
    print(f"  -> {counts} in {time.perf_counter() - t0:.2f}s")

    print("Step 2: Running 6-strategy held-out benchmark...")
    with session_scope() as db:
        admin_row = db.scalar(select(User).where(User.email == "admin@cognira.local"))
        assert admin_row is not None
        admin = CurrentUser(admin_row.id, admin_row.email, admin_row.full_name, admin_row.role, admin_row.workspace_id, admin_row.department)
        bench = run_benchmark(
            db,
            user=admin,
            split_name="held_out",
            label="Full Held-Out 6-Strategy BFSI Benchmark",
            write_artifacts=True,
            persist_to_db=True,
        )
    print(f"  -> Evaluated {bench['question_count']} held-out questions across {bench['document_count']} docs.")
    for row in bench["per_strategy"]:
        print(
            f"     {row['strategy']:10s} | R@5={row['recall_at_5']:.3f} | R@10={row['recall_at_10']:.3f} "
            f"| MRR={row['mrr']:.3f} | nDCG@5={row['ndcg_at_5']:.3f} | CitP={row['citation_precision']:.3f} "
            f"| ACL_leaks={row['acl_leak_count']} | p50={row['p50_latency_ms']:.1f}ms | p95={row['p95_latency_ms']:.1f}ms"
        )
    print(f"  -> Gate status: {bench['gate']['status']} (exit={bench['gate']['exit_code']})")

    print("Step 3: Measuring real optimization before/after timings...")
    opt = measure_optimizations()
    print(f"  -> {json.dumps(opt)}")


if __name__ == "__main__":
    main()
