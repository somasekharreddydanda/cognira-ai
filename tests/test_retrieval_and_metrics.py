"""Retrieval metrics, pure-NumPy embeddings, adaptive router, and EvalGate tests."""

from __future__ import annotations

import pytest

from evaluation.gate import evaluate_gate
from retrieval.engine import route_query
from retrieval.metrics import (
    compute_hit_rate_at_k,
    compute_mrr,
    compute_ndcg_at_k,
    compute_precision_at_k,
    compute_recall_at_k,
)


def test_true_recall_distinct_from_hit_rate():
    # Two expected docs; only one appears in top-5 -> Recall@5 = 0.5, Hit Rate@5 = 1.0
    retrieved = ["d1", "d3", "d4", "d5", "d6"]
    expected = {"d1", "d2"}
    assert compute_recall_at_k(retrieved, expected, 5) == 0.5
    assert compute_hit_rate_at_k(retrieved, expected, 5) == 1.0
    assert compute_precision_at_k(retrieved, expected, 5) == 0.2
    assert compute_mrr(retrieved, expected) == 1.0
    assert 0.0 < compute_ndcg_at_k(retrieved, expected, 5) < 1.0


def test_duplicate_retrieved_ids_do_not_inflate_recall():
    assert compute_recall_at_k(["d1", "d1", "d1"], {"d1", "d2"}, 3) == 0.5


def test_adaptive_router_selects_expected_strategies():
    assert route_query("Which regulations govern SWIFT and depend on encryption?")["strategy"] == "graphrag"
    assert route_query("Compare LCR v1 vs v2 threshold differences")["strategy"] == "combined"
    assert route_query("Look up section 2 of the long document appendix")["strategy"] == "pageindex"
    assert route_query("PCI-DSS LCR CET1")["strategy"] == "bm25"
    assert route_query("Explain our general liquidity resilience expectations")["strategy"] == "hybrid"


def test_evalgate_exit_codes():
    ok = evaluate_gate({
        "recall_at_5": 0.85, "mrr": 0.75, "citation_precision": 0.95,
        "hallucination_rate": 0.0, "acl_leak_count": 0,
    })
    assert ok["status"] == "pass" and ok["exit_code"] == 0

    fail_acl = evaluate_gate({
        "recall_at_5": 0.95, "mrr": 0.90, "citation_precision": 1.0,
        "hallucination_rate": 0.0, "acl_leak_count": 1,
    })
    assert fail_acl["status"] == "fail" and fail_acl["exit_code"] == 1
