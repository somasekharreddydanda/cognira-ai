"""Pure-Python retrieval metrics (true Recall@K strictly separated from Hit Rate@K)."""

from __future__ import annotations

import math


def compute_recall_at_k(retrieved_ids: list[str], expected_ids: set[str], k: int) -> float:
    """True multi-relevant Recall@K = |unique(topK) ∩ expected| / |expected|."""
    if not expected_ids:
        return 0.0
    top_k = list(dict.fromkeys(retrieved_ids[:k]))
    hits = len(set(top_k) & expected_ids)
    return round(hits / len(expected_ids), 6)


def compute_hit_rate_at_k(retrieved_ids: list[str], expected_ids: set[str], k: int) -> float:
    """Hit Rate@K = 1.0 if at least one expected ID appears in topK else 0.0."""
    if not expected_ids:
        return 0.0
    return 1.0 if (set(retrieved_ids[:k]) & expected_ids) else 0.0


def compute_precision_at_k(retrieved_ids: list[str], expected_ids: set[str], k: int) -> float:
    if k <= 0:
        return 0.0
    top_k = list(dict.fromkeys(retrieved_ids[:k]))
    if not top_k:
        return 0.0
    hits = len(set(top_k) & expected_ids)
    return round(hits / min(k, max(1, len(top_k))), 6)


def compute_mrr(retrieved_ids: list[str], expected_ids: set[str]) -> float:
    if not expected_ids:
        return 0.0
    seen: set[str] = set()
    rank = 0
    for item in retrieved_ids:
        if item in seen:
            continue
        seen.add(item)
        rank += 1
        if item in expected_ids:
            return round(1.0 / rank, 6)
    return 0.0


def compute_ndcg_at_k(retrieved_ids: list[str], expected_ids: set[str], k: int) -> float:
    if not expected_ids or k <= 0:
        return 0.0
    top_k = list(dict.fromkeys(retrieved_ids[:k]))
    dcg = 0.0
    for idx, item in enumerate(top_k, start=1):
        if item in expected_ids:
            dcg += 1.0 / math.log2(idx + 1)
    ideal_hits = min(len(expected_ids), k)
    idcg = sum(1.0 / math.log2(i + 1) for i in range(1, ideal_hits + 1))
    if idcg == 0.0:
        return 0.0
    return round(dcg / idcg, 6)
