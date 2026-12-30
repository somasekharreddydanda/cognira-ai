# 10 — Knowledge Graph (GraphRAG)

## Why Add a Knowledge Graph?
Questions like *"Which regulations govern SWIFT and SEPA payments and connect to RTO controls?"* require jumping across multiple concepts and documents (`DORA -> SEPA`, `DORA -> RTO`, `PCI-DSS -> AES-256`).

## How `knowledge/graph_store.py` Works
1. **Entity extraction:** Matches 30+ curated BFSI regulations (`Basel III`, `PCI-DSS`, `GDPR`, `DORA`, `SOX`, `PSD2`, `AML/BSA`, `KYC`, `SR 11-7`), regulators (`RBI`, `Federal Reserve`, `OCC`, `FATF`, `PCI SSC`), payment rails (`SWIFT`, `SEPA`, `UPI`, `ACH`, `ISO 20022`), controls (`LCR`, `NSFR`, `CET1`, `RTO/RPO`, `SAR`, `Encryption`, `MFA/RBAC`), and risks.
2. **Relation extraction:** Sentence-level rules assign typed edges (`MANDATES`, `GOVERNS`, `MITIGATES`, `SUPERSEDES`, `REPORTS_TO`, `DEPENDS_ON`, `CO_OCCURS_WITH`, `MENTIONS`) with the exact source `document_id` and `evidence_snippet`.
3. **Storage:** Stored relationally in `graph_nodes` and `graph_edges` (SQLite locally) and reconstructed as an ACL-filtered `networkx.MultiDiGraph` per caller scope.
4. **Multi-hop BFS:** `query_graph_multihop()` expands 1–3 hops from matched seed entities and returns grounded paths + a **parameterized Neo4j Cypher preview** (`$allowed_doc_ids`) showing the exact equivalent query when Neo4j is enabled.
5. **Interactive UI:** `frontend/charts.js` renders an SVG node-link graph where clicking any entity highlights all connected edges.
