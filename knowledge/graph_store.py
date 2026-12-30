"""GraphRAG entity/relation extraction, NetworkX + SQLite persistence, and multi-hop traversal.

Optional Neo4j Cypher adapter stub is documented cleanly via ``neo4j_cypher_preview()``.
Local default runs 100% in-process using SQLite tables + NetworkX.
"""

from __future__ import annotations

import re
import uuid
from typing import Any

import networkx as nx
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from backend.config import get_settings
from backend.db.models import Document, GraphEdge, GraphNode
from backend.security.auth import CurrentUser
from backend.security.rbac import authorized_doc_ids

_BFSI_ENTITIES: list[tuple[str, str, str, str]] = [
    ("reg:basel-iii", "Basel III", "regulation", r"\bbasel\s*(iii|3)\b"),
    ("reg:pci-dss", "PCI-DSS", "regulation", r"\bpci[\s\-]?dss\b"),
    ("reg:gdpr", "GDPR", "regulation", r"\bgdpr\b"),
    ("reg:dora", "DORA", "regulation", r"\bdora\b"),
    ("reg:sox", "SOX", "regulation", r"\b(sox|sarbanes[\s\-]oxley)\b"),
    ("reg:psd2", "PSD2", "regulation", r"\bpsd2\b"),
    ("reg:aml", "AML / BSA", "regulation", r"\b(aml|bsa|anti[\s\-]money\s+laundering)\b"),
    ("reg:kyc", "KYC / CDD", "regulation", r"\b(kyc|cdd|edd|customer\s+due\s+diligence)\b"),
    ("reg:sr-11-7", "SR 11-7", "regulation", r"\bsr\s*11[\s\-]7\b"),
    ("org:rbi", "RBI", "regulator", r"\brbi\b|\breserve\s+bank\s+of\s+india\b"),
    ("org:fed", "Federal Reserve", "regulator", r"\bfederal\s+reserve\b|\bfednow\b"),
    ("org:occ", "OCC", "regulator", r"\bocc\b"),
    ("org:fatf", "FATF", "regulator", r"\bfatf\b"),
    ("org:pci-ssc", "PCI SSC", "regulator", r"\bpci\s*ssc\b"),
    ("rail:swift", "SWIFT", "payment_rail", r"\bswift\b"),
    ("rail:sepa", "SEPA", "payment_rail", r"\bsepa\b"),
    ("rail:upi", "UPI", "payment_rail", r"\bupi\b"),
    ("rail:ach", "ACH", "payment_rail", r"\bach\b"),
    ("rail:iso20022", "ISO 20022", "standard", r"\biso\s*20022\b"),
    ("ctrl:lcr", "LCR", "metric_control", r"\blcr\b|liquidity\s+coverage\s+ratio"),
    ("ctrl:nsfr", "NSFR", "metric_control", r"\bnsfr\b|net\s+stable\s+funding"),
    ("ctrl:cet1", "CET1", "metric_control", r"\bcet1\b|common\s+equity\s+tier\s+1"),
    ("ctrl:rto", "RTO / RPO", "metric_control", r"\brto\b|\brpo\b"),
    ("ctrl:sar", "SAR Filing", "metric_control", r"\bsar\b|suspicious\s+activity\s+report"),
    ("ctrl:chargeback", "Chargeback Dispute", "process", r"\bchargeback\b"),
    ("ctrl:encryption", "AES-256 / TLS 1.3", "control", r"\baes[\s\-]?256\b|\btls\s*1\.3\b|tokenization"),
    ("ctrl:mfa", "MFA / RBAC", "control", r"\bmfa\b|\brbac\b|multi[\s\-]factor"),
    ("risk:fraud", "Payment Fraud", "risk", r"\bfraud\b"),
    ("risk:credit", "Credit Risk", "risk", r"\bcredit\s+risk\b|\bpd\b|\blgd\b"),
    ("risk:cyber", "Cyber Incident", "risk", r"\bbreach\b|\bransomware\b|\bcyber\b"),
    ("risk:model", "Model Hallucination Risk", "risk", r"\bhallucination\b|\bmodel\s+drift\b|\bmodel\s+risk\b"),
]

_RELATION_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("MANDATES", re.compile(r"\b(shall|must|requires?|mandates?|obligates?)\b", re.I)),
    ("GOVERNS", re.compile(r"\b(governs?|regulates?|applies\s+to|oversees?)\b", re.I)),
    ("MITIGATES", re.compile(r"\b(mitigates?|prevents?|reduces?|controls?|protects?)\b", re.I)),
    ("SUPERSEDES", re.compile(r"\b(supersedes?|replaces?|updates?|amends?)\b", re.I)),
    ("REPORTS_TO", re.compile(r"\b(reports?\s+to|escalates?\s+to|notifies?|files?\s+with)\b", re.I)),
    ("DEPENDS_ON", re.compile(r"\b(depends?\s+on|requires?\s+prior|integrated\s+with)\b", re.I)),
]


def extract_entities_and_relations(doc: Document) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Extract typed BFSI entities and sentence-grounded relationships from a document."""
    text = doc.raw_text or ""
    doc_node_key = f"doc:{doc.id}"
    nodes: dict[str, dict[str, Any]] = {
        doc_node_key: {
            "node_key": doc_node_key,
            "label": doc.title[:120],
            "node_type": "document",
            "properties": {
                "category": doc.doc_category,
                "domain": doc.domain_area,
                "version": doc.version_number,
                "effective_date": doc.effective_date,
            },
        }
    }
    edges: list[dict[str, Any]] = []
    seen_edges: set[tuple[str, str, str]] = set()

    sentences = re.split(r"(?<=[.!?])\s+|\n+", text)
    for sent in sentences:
        clean = re.sub(r"\s+", " ", sent).strip()
        if len(clean) < 12:
            continue
        found_keys: list[str] = []
        for key, label, ntype, pattern in _BFSI_ENTITIES:
            if re.search(pattern, clean, re.I):
                found_keys.append(key)
                if key not in nodes:
                    nodes[key] = {
                        "node_key": key,
                        "label": label,
                        "node_type": ntype,
                        "properties": {},
                    }
                ek = (doc_node_key, key, "MENTIONS")
                if ek not in seen_edges:
                    seen_edges.add(ek)
                    edges.append({
                        "source_key": doc_node_key,
                        "target_key": key,
                        "relation": "MENTIONS",
                        "evidence_snippet": clean[:240],
                        "weight": 1.0,
                    })

        if len(found_keys) >= 2:
            rel_name = "CO_OCCURS_WITH"
            for rname, rpat in _RELATION_RULES:
                if rpat.search(clean):
                    rel_name = rname
                    break
            for i in range(len(found_keys)):
                for j in range(i + 1, min(len(found_keys), i + 4)):
                    s_key, t_key = found_keys[i], found_keys[j]
                    ek = (s_key, t_key, rel_name)
                    if ek not in seen_edges:
                        seen_edges.add(ek)
                        edges.append({
                            "source_key": s_key,
                            "target_key": t_key,
                            "relation": rel_name,
                            "evidence_snippet": clean[:240],
                            "weight": 1.5 if rel_name != "CO_OCCURS_WITH" else 0.7,
                        })
    return list(nodes.values()), edges


def index_document_graph(db: Session, doc: Document) -> tuple[int, int]:
    """Persist extracted nodes/edges for a document (idempotent per document)."""
    remove_document_graph(db, doc.workspace_id, doc.id)
    nodes, edges = extract_entities_and_relations(doc)

    for n in nodes:
        existing = db.scalar(
            select(GraphNode).where(
                GraphNode.workspace_id == doc.workspace_id,
                GraphNode.node_key == n["node_key"],
            )
        )
        if existing:
            docs_set = sorted(set((existing.source_doc_ids or []) + [doc.id]))
            existing.source_doc_ids = docs_set
            existing.properties_json = {**(existing.properties_json or {}), **n["properties"]}
        else:
            db.add(GraphNode(
                id=f"{doc.workspace_id}:{n['node_key']}",
                workspace_id=doc.workspace_id,
                node_key=n["node_key"],
                label=n["label"],
                node_type=n["node_type"],
                source_doc_ids=[doc.id],
                properties_json=n["properties"],
            ))

    for e in edges:
        db.add(GraphEdge(
            id=f"ge-{uuid.uuid4().hex[:16]}",
            workspace_id=doc.workspace_id,
            source_key=e["source_key"],
            target_key=e["target_key"],
            relation=e["relation"],
            document_id=doc.id,
            evidence_snippet=e["evidence_snippet"],
            weight=e["weight"],
        ))
    db.flush()
    return len(nodes), len(edges)


def remove_document_graph(db: Session, workspace_id: str, doc_id: str) -> None:
    db.execute(delete(GraphEdge).where(GraphEdge.workspace_id == workspace_id, GraphEdge.document_id == doc_id))
    nodes = list(db.scalars(select(GraphNode).where(GraphNode.workspace_id == workspace_id)).all())
    for node in nodes:
        src = list(node.source_doc_ids or [])
        if doc_id in src:
            remaining = [d for d in src if d != doc_id]
            if not remaining:
                db.delete(node)
            else:
                node.source_doc_ids = remaining
    db.flush()


def build_authorized_graph(db: Session, user: CurrentUser) -> nx.MultiDiGraph:
    allowed = authorized_doc_ids(db, user, include_non_latest=True)
    g = nx.MultiDiGraph()
    nodes = db.scalars(select(GraphNode).where(GraphNode.workspace_id == user.workspace_id)).all()
    for n in nodes:
        visible_docs = [d for d in (n.source_doc_ids or []) if d in allowed]
        if not visible_docs:
            continue
        g.add_node(
            n.node_key,
            label=n.label,
            node_type=n.node_type,
            source_doc_ids=visible_docs,
            properties=n.properties_json or {},
        )
    edges = db.scalars(select(GraphEdge).where(GraphEdge.workspace_id == user.workspace_id)).all()
    for e in edges:
        if e.document_id in allowed and e.source_key in g and e.target_key in g:
            g.add_edge(
                e.source_key,
                e.target_key,
                key=e.id,
                relation=e.relation,
                document_id=e.document_id,
                evidence_snippet=e.evidence_snippet,
                weight=e.weight,
            )
    return g


def query_graph_multihop(
    db: Session,
    user: CurrentUser,
    query: str,
    *,
    max_hops: int = 2,
    top_k: int = 8,
) -> dict[str, Any]:
    """Perform ACL-filtered multi-hop BFS over the BFSI knowledge graph."""
    g = build_authorized_graph(db, user)
    q_lower = query.lower()
    q_tokens = set(re.findall(r"[a-z0-9]{2,}", q_lower))

    seed_nodes: list[str] = []
    for key, data in g.nodes(data=True):
        label_l = str(data.get("label", "")).lower()
        key_l = key.lower()
        if any(t in label_l or t in key_l for t in q_tokens if len(t) >= 3) or label_l in q_lower:
            seed_nodes.append(key)
    seed_nodes = seed_nodes[:6]

    undirected = g.to_undirected()
    visited: set[str] = set(seed_nodes)
    frontier: set[str] = set(seed_nodes)
    for _ in range(max(1, min(3, max_hops))):
        nxt: set[str] = set()
        for n in frontier:
            if n in undirected:
                for nbr in undirected.neighbors(n):
                    if nbr not in visited:
                        visited.add(nbr)
                        nxt.add(nbr)
        frontier = nxt

    evidence: list[dict[str, Any]] = []
    paths: list[str] = []
    seen_snippets: set[str] = set()

    for u, v, data in g.edges(data=True):
        if u in visited and v in visited:
            snippet = str(data.get("evidence_snippet", ""))
            doc_id = str(data.get("document_id", ""))
            rel = str(data.get("relation", "RELATED"))
            u_lbl = g.nodes[u].get("label", u)
            v_lbl = g.nodes[v].get("label", v)
            if rel != "MENTIONS":
                paths.append(f"{u_lbl} -[{rel}]-> {v_lbl} ({doc_id})")
            if snippet and snippet not in seen_snippets:
                seen_snippets.add(snippet)
                boost = 0.25 if (u in seed_nodes or v in seed_nodes) else 0.0
                if rel != "MENTIONS":
                    boost += 0.35
                evidence.append({
                    "document_id": doc_id,
                    "document_title": doc_id,
                    "section_title": f"Graph: {u_lbl} --{rel}--> {v_lbl}",
                    "page_number": 1,
                    "content": snippet,
                    "score": round(0.5 + boost + 0.1 * len(set(re.findall(r'[a-z0-9]{2,}', snippet.lower())) & q_tokens) / max(1, len(q_tokens)), 4),
                    "strategy": "graphrag",
                })

    evidence.sort(key=lambda x: x["score"], reverse=True)
    return {
        "backend": "neo4j" if get_settings().neo4j_uri else "networkx_sqlite",
        "neo4j_cypher_preview": neo4j_cypher_preview(seed_nodes, max_hops=max_hops),
        "seed_nodes": seed_nodes,
        "visited_node_count": len(visited),
        "paths": paths[:12],
        "evidence": evidence[:top_k],
    }


def export_subgraph_json(db: Session, user: CurrentUser, *, limit_nodes: int = 80) -> dict[str, Any]:
    g = build_authorized_graph(db, user)
    # Prioritize high-degree regulatory/control entities so the visual graph stays readable.
    ranked = sorted(
        g.nodes(data=True),
        key=lambda item: (0 if item[1].get("node_type") != "document" else 1, -g.degree(item[0])),
    )[:limit_nodes]
    keep = {k for k, _ in ranked}
    nodes_out = [
        {
            "id": k,
            "label": d.get("label", k),
            "type": d.get("node_type", "entity"),
            "degree": g.degree(k),
            "source_count": len(d.get("source_doc_ids", [])),
        }
        for k, d in ranked
    ]
    edges_out = []
    seen: set[tuple[str, str, str]] = set()
    for u, v, d in g.edges(data=True):
        if u in keep and v in keep:
            sig = (u, v, d.get("relation", "RELATED"))
            if sig not in seen:
                seen.add(sig)
                edges_out.append({
                    "source": u,
                    "target": v,
                    "relation": d.get("relation", "RELATED"),
                    "document_id": d.get("document_id", ""),
                    "evidence": d.get("evidence_snippet", ""),
                })
    return {
        "backend": "networkx_sqlite",
        "total_nodes": g.number_of_nodes(),
        "total_edges": g.number_of_edges(),
        "nodes": nodes_out,
        "edges": edges_out[:180],
    }


def neo4j_cypher_preview(seed_nodes: list[str], max_hops: int = 2) -> str:
    keys = ", ".join(f"'{k}'" for k in seed_nodes[:4]) or "'reg:basel-iii'"
    hops = max(1, min(3, max_hops))
    return (
        f"MATCH path = (s:Entity)-[r*1..{hops}]-(t:Entity) "
        f"WHERE s.node_key IN [{keys}] AND all(rel IN relationships(path) WHERE rel.doc_id IN $allowed_doc_ids) "
        f"RETURN path LIMIT 25;"
    )
