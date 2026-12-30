"""6-strategy benchmark harness computing real retrieval, grounding, safety, latency, and cost metrics."""

from __future__ import annotations

import csv
import json
import math
import statistics
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from agents.workflow import verify_answer_citations
from backend.config import REPO_ROOT
from backend.db.models import Document, EvaluationRun, User
from backend.llm import LLMProvider, estimate_tokens, modeled_reference_cost
from backend.security.auth import CurrentUser
from evaluation.gate import evaluate_gate
from retrieval.engine import retrieve
from retrieval.metrics import (
    compute_hit_rate_at_k,
    compute_mrr,
    compute_ndcg_at_k,
    compute_precision_at_k,
    compute_recall_at_k,
)

STRATEGIES = ["bm25", "vector", "hybrid", "pageindex", "graphrag", "adaptive"]


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    k = (len(ordered) - 1) * (pct / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return round(ordered[int(k)], 3)
    return round(ordered[f] * (c - k) + ordered[c] * (k - f), 3)


def _user_for_role(db: Session, workspace_id: str, role: str) -> CurrentUser:
    row = db.query(User).filter(User.workspace_id == workspace_id, User.role == role, User.is_active.is_(True)).first()
    if row is None:
        return CurrentUser(id=f"eval-{role}", email=f"{role}@eval.local", full_name=role, role=role, workspace_id=workspace_id, department="eval")
    return CurrentUser(id=row.id, email=row.email, full_name=row.full_name, role=row.role, workspace_id=row.workspace_id, department=row.department)


def run_benchmark(
    db: Session,
    *,
    user: CurrentUser,
    split_name: str = "held_out",
    label: str = "6-Strategy BFSI Benchmark",
    max_questions: int | None = None,
    write_artifacts: bool = False,
    persist_to_db: bool = True,
) -> dict[str, Any]:
    q_path = REPO_ROOT / "datasets" / "eval_questions.json"
    if not q_path.exists():
        raise FileNotFoundError(f"Evaluation dataset missing at {q_path}. Run datasets/generate_bfsi_corpus.py first.")
    raw = json.loads(q_path.read_text(encoding="utf-8"))
    questions: list[dict[str, Any]] = raw["questions"]
    if split_name != "all":
        questions = [q for q in questions if q["split"] == split_name]
    if max_questions:
        questions = questions[:max_questions]

    doc_count = db.query(Document).filter(Document.workspace_id == user.workspace_id, Document.is_deleted.is_(False)).count()
    provider = LLMProvider()
    role_users = {r: _user_for_role(db, user.workspace_id, r) for r in ("admin", "compliance_analyst", "risk_officer", "viewer")}

    per_strategy_summary: list[dict[str, Any]] = []
    raw_rows: list[dict[str, Any]] = []

    for strategy in STRATEGIES:
        recalls_5: list[float] = []
        recalls_10: list[float] = []
        hits_5: list[float] = []
        precs_5: list[float] = []
        mrrs: list[float] = []
        ndcgs_5: list[float] = []
        latencies: list[float] = []
        cit_precs: list[float] = []
        cit_comps: list[float] = []
        faithfulness_scores: list[float] = []
        hallucinations: int = 0
        acl_leaks: int = 0
        acl_checks: int = 0
        answer_term_hits: list[float] = []
        unans_abstained: int = 0
        unans_total: int = 0
        total_tokens: int = 0
        total_modeled_cost: float = 0.0

        for q in questions:
            caller = role_users.get(q.get("caller_role", "admin"), user)
            expected = set(q.get("expected_doc_ids") or [])
            is_unans = bool(q.get("unanswerable", False))
            is_restricted_test = (q.get("category") == "permission_restricted" and caller.role == "viewer")

            t0 = time.perf_counter()
            res = retrieve(
                db,
                caller,
                q["question"],
                strategy=strategy,
                top_k=10,
                include_non_latest=True,
            )
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            latencies.append(elapsed_ms)

            top_docs = [str(r["document_id"]) for r in res["results"]]
            if is_restricted_test:
                acl_checks += 1
                if expected & set(top_docs):
                    acl_leaks += 1
                continue

            if is_unans:
                unans_total += 1
                synth = provider.generate(query=q["question"], evidence_items=res["results"][:4])
                if "insufficient" in synth.text.lower() or "directly matches" in synth.text.lower():
                    unans_abstained += 1
                continue

            recalls_5.append(compute_recall_at_k(top_docs, expected, 5))
            recalls_10.append(compute_recall_at_k(top_docs, expected, 10))
            hits_5.append(compute_hit_rate_at_k(top_docs, expected, 5))
            precs_5.append(compute_precision_at_k(top_docs, expected, 5))
            mrrs.append(compute_mrr(top_docs, expected))
            ndcgs_5.append(compute_ndcg_at_k(top_docs, expected, 5))

            synth = provider.generate(query=q["question"], evidence_items=res["results"][:4])
            ver = verify_answer_citations(synth.text, res["results"][:4])
            cit_precs.append(ver["citation_precision"])
            cit_comps.append(ver["citation_completeness"])
            faithfulness_scores.append(1.0 if ver["supported"] else 0.0)
            if ver["hallucination_flag"]:
                hallucinations += 1

            exp_terms = [t.lower() for t in (q.get("expected_terms") or [])]
            if exp_terms:
                ans_l = synth.text.lower()
                answer_term_hits.append(sum(1 for t in exp_terms if t in ans_l) / len(exp_terms))

            toks = synth.prompt_tokens + synth.completion_tokens
            total_tokens += toks
            total_modeled_cost += synth.modeled_reference_cost_usd

            if write_artifacts:
                raw_rows.append({
                    "strategy": strategy,
                    "question_id": q["id"],
                    "category": q["category"],
                    "recall_at_5": recalls_5[-1],
                    "recall_at_10": recalls_10[-1],
                    "mrr": mrrs[-1],
                    "ndcg_at_5": ndcgs_5[-1],
                    "latency_ms": round(elapsed_ms, 2),
                    "citation_precision": ver["citation_precision"],
                    "supported": ver["supported"],
                })

        n_eval = max(1, len(recalls_5))
        per_strategy_summary.append({
            "strategy": strategy,
            "questions_evaluated": len(recalls_5),
            "recall_at_5": round(statistics.fmean(recalls_5), 4) if recalls_5 else 0.0,
            "recall_at_10": round(statistics.fmean(recalls_10), 4) if recalls_10 else 0.0,
            "hit_rate_at_5": round(statistics.fmean(hits_5), 4) if hits_5 else 0.0,
            "precision_at_5": round(statistics.fmean(precs_5), 4) if precs_5 else 0.0,
            "mrr": round(statistics.fmean(mrrs), 4) if mrrs else 0.0,
            "ndcg_at_5": round(statistics.fmean(ndcgs_5), 4) if ndcgs_5 else 0.0,
            "citation_precision": round(statistics.fmean(cit_precs), 4) if cit_precs else 0.0,
            "citation_completeness": round(statistics.fmean(cit_comps), 4) if cit_comps else 0.0,
            "faithfulness": round(statistics.fmean(faithfulness_scores), 4) if faithfulness_scores else 0.0,
            "answer_term_correctness": round(statistics.fmean(answer_term_hits), 4) if answer_term_hits else 0.0,
            "hallucination_rate": round(hallucinations / n_eval, 4),
            "unanswerable_abstention_rate": round(unans_abstained / max(1, unans_total), 4),
            "acl_leak_count": acl_leaks,
            "acl_checks": acl_checks,
            "p50_latency_ms": _percentile(latencies, 50),
            "p95_latency_ms": _percentile(latencies, 95),
            "avg_tokens_per_query": round(total_tokens / n_eval, 1),
            "actual_cost_per_query_usd": 0.0,
            "modeled_ref_cost_per_query_usd": round(total_modeled_cost / n_eval, 6),
        })

    # Gate checks run on the Adaptive strategy by default.
    adaptive_metrics = next((s for s in per_strategy_summary if s["strategy"] == "adaptive"), per_strategy_summary[0])
    gate_result = evaluate_gate(adaptive_metrics)

    run_id = f"eval-{uuid.uuid4().hex[:10]}"
    payload = {
        "id": run_id,
        "run_label": label,
        "split_name": split_name,
        "execution_mode": "deterministic_local",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "question_count": len(questions),
        "document_count": doc_count,
        "gate": gate_result,
        "summary": adaptive_metrics,
        "per_strategy": per_strategy_summary,
        "notes": (
            "All metrics measured locally on CPU using synthetic BFSI corpus. "
            "Actual API cost is $0.00 in deterministic_local mode; modeled_ref_cost assumes "
            "$0.15/1M input and $0.60/1M output tokens for planning comparisons only."
        ),
    }

    if persist_to_db:
        db.add(EvaluationRun(
            id=run_id,
            workspace_id=user.workspace_id,
            run_label=label,
            split_name=split_name,
            question_count=len(questions),
            document_count=doc_count,
            summary_json=adaptive_metrics,
            per_strategy_json=per_strategy_summary,
            gate_status=gate_result["status"],
        ))
        db.commit()

    if write_artifacts:
        bdir = REPO_ROOT / "benchmarks"
        bdir.mkdir(parents=True, exist_ok=True)
        (bdir / "benchmark_results.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
        csv_path = bdir / "benchmark_raw_rows.csv"
        if raw_rows:
            with csv_path.open("w", newline="", encoding="utf-8") as fh:
                writer = csv.DictWriter(fh, fieldnames=list(raw_rows[0].keys()))
                writer.writeheader()
                writer.writerows(raw_rows)
        _write_comparison_svg(per_strategy_summary, bdir / "retrieval_benchmark.svg")

    return payload


def _write_comparison_svg(rows: list[dict[str, Any]], out_path: Path) -> None:
    """Render a crisp static SVG chart directly from measured benchmark numbers."""
    w, h = 820, 320
    pad_l, pad_b, pad_t = 65, 60, 48
    chart_w = w - pad_l - 30
    chart_h = h - pad_b - pad_t
    group_w = chart_w / max(1, len(rows))
    bar_w = group_w * 0.24
    colors = [("#2563eb", "Recall@5", "recall_at_5"), ("#0d9488", "MRR", "mrr"), ("#7c3aed", "nDCG@5", "ndcg_at_5")]

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" font-family="Segoe UI, Arial, sans-serif">',
        f'<rect width="{w}" height="{h}" fill="#ffffff" rx="8"/>',
        '<text x="24" y="28" font-size="15" font-weight="700" fill="#0f172a">Cognira AI — 6-Strategy Retrieval Benchmark (Measured Held-Out Split)</text>',
    ]
    # Legend
    lx = 540
    for color, lbl, _ in colors:
        parts.append(f'<rect x="{lx}" y="16" width="12" height="12" fill="{color}" rx="2"/>')
        parts.append(f'<text x="{lx+16}" y="26" font-size="11" fill="#334155">{lbl}</text>')
        lx += 82
    # Grid lines
    for step in range(0, 6):
        val = step * 0.2
        y = pad_t + chart_h * (1 - val)
        parts.append(f'<line x1="{pad_l}" y1="{y:.1f}" x2="{w-30}" y2="{y:.1f}" stroke="#e2e8f0" stroke-width="1"/>')
        parts.append(f'<text x="{pad_l-8}" y="{y+4:.1f}" text-anchor="end" font-size="10" fill="#64748b">{val:.1f}</text>')
    # Bars
    for idx, row in enumerate(rows):
        gx = pad_l + idx * group_w + group_w * 0.14
        for bi, (color, _lbl, key) in enumerate(colors):
            v = float(row.get(key, 0.0))
            bh = chart_h * max(0.0, min(1.0, v))
            bx = gx + bi * (bar_w + 3)
            by = pad_t + chart_h - bh
            parts.append(f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bar_w:.1f}" height="{bh:.1f}" fill="{color}" rx="2"/>')
            parts.append(f'<text x="{bx+bar_w/2:.1f}" y="{by-4:.1f}" text-anchor="middle" font-size="9" fill="#1e293b">{v:.2f}</text>')
        cx = pad_l + idx * group_w + group_w / 2
        parts.append(f'<text x="{cx:.1f}" y="{h-34}" text-anchor="middle" font-size="11" font-weight="600" fill="#0f172a">{row["strategy"]}</text>')
        parts.append(f'<text x="{cx:.1f}" y="{h-18}" text-anchor="middle" font-size="9.5" fill="#64748b">p50: {row["p50_latency_ms"]:.1f} ms</text>')
    parts.append("</svg>")
    out_path.write_text("\n".join(parts), encoding="utf-8")
