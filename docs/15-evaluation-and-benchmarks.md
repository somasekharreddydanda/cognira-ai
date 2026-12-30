# 15 — Evaluation and Benchmarks

## Dataset (`datasets/`)
- **110 synthetic BFSI documents** across banking, payments, insurance, and compliance (`policy`, `regulatory_circular`, `sop`, `compliance_manual`, `incident_report`, `financial_report`), including version pairs (`v1`/`v2`), intentional RTO/RPO contradictions, Markdown tables, an indirect prompt-injection sample, and role-restricted AML/Board documents.
- **220 evaluation questions** (`115` `held_out`, `105` `dev`) spanning all 8 categories: `single_doc`, `multi_doc`, `multi_hop`, `table`, `contradictory`, `unanswerable`, `permission_restricted`, `version_comparison`.
- **Label origin honesty:** Every question tags `label_origin` (`hand_authored_anchored` vs `rule_verified_synthetic`).

## Actual Measured Held-Out Benchmark (`benchmarks/benchmark_results.json`)
Executed locally on CPU (`115` held-out questions, `110` docs, `deterministic_local` mode, actual API cost `$0.00`):

| Strategy | Recall@5 | Recall@10 | MRR | nDCG@5 | Cit Prec | Halluc | ACL Leaks | p50 ms | p95 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `bm25` | 0.997 | 0.997 | 0.996 | 0.994 | 1.000 | 0.000 | 0 | 6.7 | 11.9 |
| `vector` | 0.971 | 0.988 | 0.993 | 0.968 | 1.000 | 0.000 | 0 | 6.3 | 9.0 |
| `hybrid` | 0.985 | 0.989 | 0.996 | 0.987 | 1.000 | 0.000 | 0 | 9.9 | 13.0 |
| `pageindex` | 0.662 | 0.670 | 0.709 | 0.672 | 1.000 | 0.000 | 0 | 21.0 | 32.5 |
| `graphrag` | 0.989 | 0.996 | 0.996 | 0.989 | 1.000 | 0.000 | 0 | 39.3 | 119.8 |
| `adaptive` | 0.989 | 0.996 | 0.996 | 0.989 | 1.000 | 0.000 | 0 | 14.8 | 132.9 |

## Critical Caveat (Why Numbers Are High)
96 of the 110 documents are templated synthetic records containing unique control IDs (`BFSI-CTRL-0042`). On real-world messy scanned PDFs with paraphrases and synonyms, lexical Recall@5 will be substantially lower — **never treat synthetic benchmark scores as production guarantees**. Notice also that deterministic `pageindex` (`0.662`) trailed BM25 because short documents lack deep nested chapter trees and no LLM reasoning pass was enabled.
