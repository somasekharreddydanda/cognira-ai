"""Six-strategy ACL-enforced retrieval engine + adaptive query router."""

from __future__ import annotations

import re
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any

import numpy as np
from rank_bm25 import BM25Okapi
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.db.models import Document, DocumentChunk
from backend.observability.metrics import RETRIEVAL_LATENCY_MS, RETRIEVAL_QUERIES
from backend.security.auth import CurrentUser
from backend.security.rbac import compute_acl_signature, list_authorized_documents
from knowledge.graph_store import query_graph_multihop
from knowledge.pageindex_adapter import search_tree_nodes

_STOPWORDS = frozenset({
    "the", "and", "for", "with", "that", "this", "from", "are", "was", "were",
    "what", "which", "when", "where", "how", "does", "into", "under", "about",
    "have", "has", "had", "not", "but", "can", "all", "any", "shall", "must",
})


def _tokenize(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9]{2,}", text.lower()) if t not in _STOPWORDS]


@dataclass
class _LocalTfidfSVD:
    """Pure-NumPy TF-IDF + Truncated SVD embedder (zero sklearn DLL dependency)."""

    vocab: dict[str, int]
    idf: np.ndarray
    components: np.ndarray | None  # shape: (k, vocab_size)

    @staticmethod
    def _extract_terms(text: str) -> list[str]:
        toks = _tokenize(text)
        bigrams = [f"{toks[i]}_{toks[i+1]}" for i in range(len(toks) - 1)]
        return toks + bigrams

    @classmethod
    def fit_transform(cls, texts: list[str], *, max_features: int = 3072, n_components: int = 64) -> tuple[_LocalTfidfSVD, np.ndarray]:
        doc_terms = [cls._extract_terms(t) for t in texts]
        df: Counter[str] = Counter()
        for terms in doc_terms:
            for term in set(terms):
                df[term] += 1
        top_terms = [t for t, _ in df.most_common(max_features)]
        vocab = {t: i for i, t in enumerate(top_terms)}
        n_docs = len(texts)
        v_size = len(vocab)
        if n_docs == 0 or v_size == 0:
            return cls(vocab={}, idf=np.zeros(0, dtype=np.float32), components=None), np.zeros((n_docs, 1), dtype=np.float32)

        idf = np.array([np.log((1.0 + n_docs) / (1.0 + df[t])) + 1.0 for t in top_terms], dtype=np.float32)
        mat = np.zeros((n_docs, v_size), dtype=np.float32)
        for row_idx, terms in enumerate(doc_terms):
            counts = Counter(terms)
            for term, cnt in counts.items():
                col = vocab.get(term)
                if col is not None:
                    mat[row_idx, col] = (1.0 + np.log(cnt)) * idf[col]
        row_norms = np.linalg.norm(mat, axis=1, keepdims=True)
        row_norms[row_norms == 0] = 1.0
        mat = mat / row_norms

        k = min(n_components, n_docs - 1, v_size - 1)
        if k >= 4:
            # Economy SVD via NumPy (robust & fast on CPU for enterprise KB slices up to thousands of chunks).
            u, s, vt = np.linalg.svd(mat, full_matrices=False)
            components = vt[:k, :].astype(np.float32)
            dense = (u[:, :k] * s[:k]).astype(np.float32)
        else:
            components = None
            dense = mat.astype(np.float32)
        d_norms = np.linalg.norm(dense, axis=1, keepdims=True)
        d_norms[d_norms == 0] = 1.0
        return cls(vocab=vocab, idf=idf, components=components), (dense / d_norms).astype(np.float32)

    def transform_one(self, query: str) -> np.ndarray:
        v_size = len(self.vocab)
        if v_size == 0:
            return np.zeros(1, dtype=np.float32)
        vec = np.zeros(v_size, dtype=np.float32)
        counts = Counter(self._extract_terms(query))
        for term, cnt in counts.items():
            col = self.vocab.get(term)
            if col is not None:
                vec[col] = (1.0 + np.log(cnt)) * self.idf[col]
        nrm = float(np.linalg.norm(vec)) or 1.0
        vec = vec / nrm
        dense = (self.components @ vec) if self.components is not None else vec
        d_norm = float(np.linalg.norm(dense)) or 1.0
        return (dense / d_norm).astype(np.float32)


@dataclass
class _WorkspaceIndex:
    signature: str
    chunk_records: list[dict[str, Any]]
    bm25: BM25Okapi | None
    embedder: _LocalTfidfSVD | None
    embeddings: np.ndarray | None
    doc_trees: list[dict[str, Any]]
    doc_map: dict[str, dict[str, Any]]


_INDEX_LOCK = threading.Lock()
_INDEX_CACHE: dict[str, _WorkspaceIndex] = {}


def invalidate_retrieval_cache(workspace_id: str | None = None) -> None:
    with _INDEX_LOCK:
        if workspace_id is None:
            _INDEX_CACHE.clear()
        else:
            stale = [k for k in _INDEX_CACHE if k.startswith(f"{workspace_id}:")]
            for k in stale:
                _INDEX_CACHE.pop(k, None)


def _get_or_build_index(
    db: Session,
    user: CurrentUser,
    *,
    include_non_latest: bool = False,
) -> tuple[_WorkspaceIndex, list[Document]]:
    auth_docs = list_authorized_documents(db, user, include_non_latest=include_non_latest)
    sig = compute_acl_signature(auth_docs)
    cache_key = f"{user.workspace_id}:{sig}:{'all' if include_non_latest else 'latest'}"

    with _INDEX_LOCK:
        cached = _INDEX_CACHE.get(cache_key)
        if cached is not None:
            return cached, auth_docs

    doc_map = {
        d.id: {
            "id": d.id,
            "title": d.title,
            "doc_category": d.doc_category,
            "domain_area": d.domain_area,
            "version_number": d.version_number,
            "effective_date": d.effective_date,
            "classification": d.classification,
            "doc_family_id": d.doc_family_id,
        }
        for d in auth_docs
    }
    doc_ids = list(doc_map.keys())
    chunks: list[DocumentChunk] = []
    if doc_ids:
        chunks = list(
            db.scalars(
                select(DocumentChunk)
                .where(
                    DocumentChunk.workspace_id == user.workspace_id,
                    DocumentChunk.document_id.in_(doc_ids),
                )
                .order_by(DocumentChunk.document_id, DocumentChunk.chunk_index)
            ).all()
        )

    records: list[dict[str, Any]] = []
    tokenized_corpus: list[list[str]] = []
    raw_texts: list[str] = []
    for ch in chunks:
        meta = doc_map[ch.document_id]
        text_for_search = f"{meta['title']} {ch.section_title} {ch.content}"
        toks = _tokenize(text_for_search)
        tokenized_corpus.append(toks or ["empty"])
        raw_texts.append(text_for_search)
        records.append({
            "chunk_id": ch.id,
            "document_id": ch.document_id,
            "document_title": meta["title"],
            "doc_category": meta["doc_category"],
            "domain_area": meta["domain_area"],
            "version_number": meta["version_number"],
            "effective_date": meta["effective_date"],
            "classification": meta["classification"],
            "section_title": ch.section_title,
            "page_number": ch.page_number,
            "content": ch.content,
            "token_count": ch.token_count,
        })

    bm25 = BM25Okapi(tokenized_corpus) if tokenized_corpus else None

    embedder: _LocalTfidfSVD | None = None
    embeddings: np.ndarray | None = None
    if raw_texts:
        try:
            embedder, embeddings = _LocalTfidfSVD.fit_transform(raw_texts, max_features=3072, n_components=64)
        except Exception:
            embedder, embeddings = None, None

    doc_trees = [
        {"document_id": d.id, "title": d.title, "tree": d.pageindex_tree_json or {}}
        for d in auth_docs
    ]

    built = _WorkspaceIndex(
        signature=sig,
        chunk_records=records,
        bm25=bm25,
        embedder=embedder,
        embeddings=embeddings,
        doc_trees=doc_trees,
        doc_map=doc_map,
    )
    with _INDEX_LOCK:
        # Bound cache size to avoid unbounded memory growth across ACL churn.
        if len(_INDEX_CACHE) > 24:
            _INDEX_CACHE.clear()
        _INDEX_CACHE[cache_key] = built
    return built, auth_docs


def _apply_filters(records: list[dict[str, Any]], filters: dict[str, Any] | None) -> set[int] | None:
    if not filters:
        return None
    allowed: set[int] = set()
    cat = filters.get("doc_category")
    dom = filters.get("domain_area")
    cls = filters.get("classification")
    for idx, r in enumerate(records):
        if cat and r.get("doc_category") != cat:
            continue
        if dom and r.get("domain_area") != dom:
            continue
        if cls and r.get("classification") != cls:
            continue
        allowed.add(idx)
    return allowed


def _search_bm25(
    index: _WorkspaceIndex,
    query: str,
    top_k: int,
    allowed_indices: set[int] | None = None,
) -> list[dict[str, Any]]:
    if not index.bm25 or not index.chunk_records:
        return []
    q_toks = _tokenize(query)
    if not q_toks:
        return []
    scores = index.bm25.get_scores(q_toks)
    ranked = np.argsort(scores)[::-1]
    out: list[dict[str, Any]] = []
    for idx in ranked:
        i = int(idx)
        if allowed_indices is not None and i not in allowed_indices:
            continue
        sc = float(scores[i])
        if sc <= 0.0 and len(out) >= 1:
            break
        item = dict(index.chunk_records[i])
        item["score"] = round(sc, 5)
        item["strategy"] = "bm25"
        out.append(item)
        if len(out) >= top_k:
            break
    return out


def _search_vector(
    index: _WorkspaceIndex,
    query: str,
    top_k: int,
    allowed_indices: set[int] | None = None,
) -> list[dict[str, Any]]:
    if index.embeddings is None or index.embedder is None or not index.chunk_records:
        return []
    q_vec = index.embedder.transform_one(query)
    sims = index.embeddings @ q_vec
    ranked = np.argsort(sims)[::-1]
    out: list[dict[str, Any]] = []
    for idx in ranked:
        i = int(idx)
        if allowed_indices is not None and i not in allowed_indices:
            continue
        item = dict(index.chunk_records[i])
        item["score"] = round(float(sims[i]), 5)
        item["strategy"] = "vector"
        item["embedding_backend"] = "local_tfidf_svd"
        out.append(item)
        if len(out) >= top_k:
            break
    return out


def _rrf_fuse(lists: list[list[dict[str, Any]]], top_k: int, rrf_k: int = 60) -> list[dict[str, Any]]:
    scores: dict[str, float] = {}
    items: dict[str, dict[str, Any]] = {}
    sources_map: dict[str, list[str]] = {}
    for res_list in lists:
        for rank, item in enumerate(res_list, start=1):
            uid = str(item.get("chunk_id") or f"{item.get('document_id')}:{item.get('page_number')}:{item.get('section_title')}")
            scores[uid] = scores.get(uid, 0.0) + 1.0 / (rrf_k + rank)
            if uid not in items:
                items[uid] = dict(item)
            src = str(item.get("strategy", ""))
            if src and src not in sources_map.setdefault(uid, []):
                sources_map[uid].append(src)
    ranked_uids = sorted(scores, key=lambda u: scores[u], reverse=True)
    fused: list[dict[str, Any]] = []
    for uid in ranked_uids[:top_k]:
        it = items[uid]
        it["rrf_score"] = round(scores[uid], 6)
        it["score"] = it["rrf_score"]
        it["fused_from"] = sources_map.get(uid, [])
        fused.append(it)
    return fused


def _rerank(query: str, items: list[dict[str, Any]], top_k: int) -> list[dict[str, Any]]:
    """Lightweight deterministic cross-score reranker (coverage + phrase + heading + dedup)."""
    q_toks = set(_tokenize(query))
    q_lower = query.strip().lower()
    seen_doc_content: set[str] = set()
    scored: list[dict[str, Any]] = []
    for item in items:
        content = str(item.get("content", ""))
        dedup_key = f"{item.get('document_id')}:{content[:100].lower()}"
        if dedup_key in seen_doc_content:
            continue
        seen_doc_content.add(dedup_key)
        c_toks = set(_tokenize(content + " " + str(item.get("section_title", "")) + " " + str(item.get("document_title", ""))))
        coverage = len(q_toks & c_toks) / max(1, len(q_toks)) if q_toks else 0.0
        title_cov = len(q_toks & set(_tokenize(str(item.get("document_title", "")) + " " + str(item.get("section_title", ""))))) / max(1, len(q_toks)) if q_toks else 0.0
        phrase_boost = 0.2 if (len(q_lower) > 5 and q_lower in content.lower()) else 0.0
        base = float(item.get("score", 0.0))
        rerank_score = round(0.55 * coverage + 0.25 * title_cov + phrase_boost + min(0.2, base * 4.0), 5)
        new_item = dict(item)
        new_item["rerank_score"] = rerank_score
        new_item["score"] = rerank_score
        scored.append(new_item)
    scored.sort(key=lambda x: x["rerank_score"], reverse=True)
    return scored[:top_k]


def route_query(query: str) -> dict[str, Any]:
    """Measurable deterministic adaptive retrieval policy router."""
    ql = query.lower()
    has_graph_cue = bool(re.search(r"\b(relationship|related to|depends? on|govern|connect|multi[\s\-]?hop|chain|which regulations?|which entities|mandates?)\b", ql))
    has_tree_cue = bool(re.search(r"\b(section|chapter|page|table of contents|clause|article|long document|appendix|overview of)\b", ql))
    has_compare_cue = bool(re.search(r"\b(compare|difference|versus|\bvs\b|v1|v2|version|contradict|conflict|changed)\b", ql))
    has_exact_code = bool(re.search(r"\b([A-Z]{2,6}-\d{2,4}|ISO\s*20022|SR\s*11-7|PCI[\s\-]?DSS|CET1|LCR|NSFR|RTO|RPO|T\+\d)\b", query))
    word_count = len(query.split())

    if has_graph_cue:
        return {
            "strategy": "graphrag",
            "secondary_strategy": "hybrid",
            "confidence": 0.86,
            "rationale": "Relational/multi-hop keywords detected; prioritize Knowledge Graph traversal.",
        }
    if has_compare_cue:
        return {
            "strategy": "combined",
            "secondary_strategy": "hybrid",
            "confidence": 0.88,
            "rationale": "Version comparison or contradiction intent detected; combine hybrid + PageIndex + graph.",
        }
    if has_tree_cue:
        return {
            "strategy": "pageindex",
            "secondary_strategy": "hybrid",
            "confidence": 0.82,
            "rationale": "Section/structural navigation intent detected; use PageIndex tree search.",
        }
    if has_exact_code and word_count <= 9:
        return {
            "strategy": "bm25",
            "secondary_strategy": "hybrid",
            "confidence": 0.80,
            "rationale": "Short query with exact regulatory code/acronym; favor BM25 lexical match.",
        }
    if word_count >= 12:
        return {
            "strategy": "hybrid",
            "secondary_strategy": "pageindex",
            "confidence": 0.84,
            "rationale": "Complex natural-language query; use RRF Hybrid RAG with reranking.",
        }
    return {
        "strategy": "hybrid",
        "secondary_strategy": "vector",
        "confidence": 0.78,
        "rationale": "Default balanced RRF Hybrid RAG (BM25 + dense SVD + rerank).",
    }


def retrieve(
    db: Session,
    user: CurrentUser,
    query: str,
    *,
    strategy: str = "adaptive",
    top_k: int = 6,
    filters: dict[str, Any] | None = None,
    include_non_latest: bool = False,
    allow_fallback: bool = True,
) -> dict[str, Any]:
    """Execute one of the 6 retrieval strategies (plus adaptive/combined) with ACL enforcement."""
    start = time.perf_counter()
    index, auth_docs = _get_or_build_index(db, user, include_non_latest=include_non_latest)
    allowed_indices = _apply_filters(index.chunk_records, filters)
    acl_sig = index.signature

    routing = route_query(query) if strategy == "adaptive" else {
        "strategy": strategy,
        "secondary_strategy": "hybrid",
        "confidence": 1.0,
        "rationale": f"Explicitly requested strategy '{strategy}'.",
    }
    chosen = routing["strategy"]
    fallback_triggered = False
    graph_meta: dict[str, Any] = {}

    if chosen == "bm25":
        results = _search_bm25(index, query, top_k, allowed_indices)
    elif chosen == "vector":
        results = _search_vector(index, query, top_k, allowed_indices)
    elif chosen == "hybrid":
        with ThreadPoolExecutor(max_workers=2) as pool:
            f_bm25 = pool.submit(_search_bm25, index, query, top_k * 2, allowed_indices)
            f_vec = pool.submit(_search_vector, index, query, top_k * 2, allowed_indices)
            fused = _rrf_fuse([f_bm25.result(), f_vec.result()], top_k * 2)
        results = _rerank(query, fused, top_k)
        for r in results:
            r["strategy"] = "hybrid"
    elif chosen == "pageindex":
        raw_pi = search_tree_nodes(index.doc_trees, query, top_k=top_k)
        if filters:
            raw_pi = [
                it for it in raw_pi
                if (not filters.get("doc_category") or index.doc_map.get(it["document_id"], {}).get("doc_category") == filters["doc_category"])
                and (not filters.get("domain_area") or index.doc_map.get(it["document_id"], {}).get("domain_area") == filters["domain_area"])
            ]
        results = raw_pi
    elif chosen == "graphrag":
        graph_res = query_graph_multihop(db, user, query, max_hops=2, top_k=top_k)
        graph_meta = {
            "backend": graph_res["backend"],
            "seed_nodes": graph_res["seed_nodes"],
            "visited_node_count": graph_res["visited_node_count"],
            "paths": graph_res["paths"],
            "neo4j_cypher_preview": graph_res["neo4j_cypher_preview"],
        }
        vec_res = _search_vector(index, query, top_k, allowed_indices)
        bm_res = _search_bm25(index, query, top_k, allowed_indices)
        fused = _rrf_fuse([graph_res["evidence"], vec_res, bm_res], top_k * 2)
        results = _rerank(query, fused, top_k)
        for r in results:
            r["strategy"] = "graphrag"
    elif chosen == "combined":
        graph_res = query_graph_multihop(db, user, query, max_hops=2, top_k=top_k)
        graph_meta = {
            "backend": graph_res["backend"],
            "seed_nodes": graph_res["seed_nodes"],
            "paths": graph_res["paths"],
        }
        bm_res = _search_bm25(index, query, top_k * 2, allowed_indices)
        vec_res = _search_vector(index, query, top_k * 2, allowed_indices)
        pi_res = search_tree_nodes(index.doc_trees, query, top_k=top_k)
        fused = _rrf_fuse([bm_res, vec_res, pi_res, graph_res["evidence"]], top_k * 2)
        results = _rerank(query, fused, top_k)
        for r in results:
            r["strategy"] = "combined"
    else:
        raise ValueError(f"Unknown retrieval strategy: {chosen}")

    # Corrective fallback if initial evidence is absent or weak (bounded: 1 hop max).
    top_score = float(results[0]["score"]) if results else 0.0
    if allow_fallback and strategy == "adaptive" and (not results or (chosen in {"pageindex", "bm25"} and top_score < 0.25)):
        fallback_triggered = True
        bm_fb = _search_bm25(index, query, top_k * 2, allowed_indices)
        vec_fb = _search_vector(index, query, top_k * 2, allowed_indices)
        fused = _rrf_fuse([results, bm_fb, vec_fb], top_k * 2)
        results = _rerank(query, fused, top_k)
        chosen = f"{chosen}->hybrid_fallback"

    latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
    RETRIEVAL_QUERIES.labels(strategy=chosen, cache_hit="false").inc()
    RETRIEVAL_LATENCY_MS.labels(strategy=chosen).observe(latency_ms)

    return {
        "query": query,
        "requested_strategy": strategy,
        "strategy_selected": chosen,
        "routing": routing,
        "fallback_triggered": fallback_triggered,
        "authorized_doc_count": len(auth_docs),
        "acl_signature": acl_sig,
        "latency_ms": latency_ms,
        "graph_meta": graph_meta,
        "results": results,
    }
