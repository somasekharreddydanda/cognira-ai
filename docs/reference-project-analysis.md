# Reference Project Analysis: OpenKB & PageIndex

This analysis documents the actual source code inspected from isolated local clones of the upstream repositories before designing Cognira AI. Neither repository was renamed or republished; Cognira AI integrates their concepts, schemas, and data formats through original, attributed adapters.

## Inspected Upstream Versions

| Project | Repository | Commit SHA | Commit Date | License | Version |
| --- | --- | --- | --- | --- | --- |
| **OpenKB** | `https://github.com/VectifyAI/OpenKB` | `ff54396e575ee6feb0113b631a34caa082b441cc` | `2026-07-22T11:44:01+08:00` | Apache-2.0 (`Copyright 2026 Vectify AI`) | VCS dynamic (`hatch-vcs`) |
| **PageIndex** | `https://github.com/VectifyAI/PageIndex` | `75804be856f44098d955f677d2b6ac83e8a5a4dd` | `2026-12-17T19:10:59+08:00` | MIT (`Copyright 2025 Vectify AI`) | `0.8.13` |

## Host Environment Smoke Checks (Executed 2026-12-30)

Before designing adapters, we executed zero-LLM smoke checks against the isolated clones using Python `3.12.10` (Windows 11, 12 logical cores, 16.86 GB RAM, 80.8 GB free disk, CPU-only):

- `openkb.frontmatter.parse()` and `openkb.frontmatter.block()` / `kv_line()` — **succeeded** without LLM keys or extra dependencies.
- `openkb.tree_renderer.render_summary_md()` — **succeeded**, producing valid OKF-style summary Markdown with `type: "Summary"`, `doc_type: pageindex`, and `full_text: "sources/<name>.json"`.
- `openkb.schema.PAGE_CONTENT_DIRS` — returned `('summaries', 'concepts', 'entities')`.
- `openkb.lint` import — **failed** in host environment with `ModuleNotFoundError: No module named 'portalocker'`.
- OpenKB sample wiki (`examples/commands/sample-wiki/`) — **14 Markdown files** confirmed.
- PageIndex sample output (`examples/results/Regulation Best Interest_Interpretive release_structure.json`) — confirmed schema keys `['doc_name', 'doc_description', 'structure']` with 4 top-level nodes.
- PageIndex `pageindex/page_index_md.py` AST inspection — confirmed 9 functions (`get_node_summary`, `generate_summaries_for_structure_md`, `extract_nodes_from_markdown`, `extract_node_text_content`, `update_node_list_with_text_token_count`, `tree_thinning_for_index`, `build_tree_from_nodes`, `clean_tree_for_output`, `md_to_tree`).
- Missing optional upstream dependencies in host Python: `litellm`, `markitdown`, `agents` (`openai-agents`), `trafilatura`, `pypdfium2`, `portalocker`, `PyPDF2`, `sortedcontainers`, `json_repair`.

## Critical Upstream Dependency Conflict Found

Inspecting both `pyproject.toml` files uncovered an active dependency conflict between upstream HEAD commits:

| Package | OpenKB HEAD (`ff54396`) | PageIndex HEAD (`75804be`) | Host Python Env |
| --- | --- | --- | --- |
| `pageindex` | `==0.3.0.dev3` | `0.8.13` (self) | installed (older/env copy) |
| `openai` | `==2.44.0` (pinned for `openai-agents 0.17.3` issue #187) | `>=2.45.0` | `3.62.2` |
| `openai-agents` | `==0.17.3` | `>=0.20.0` | missing |
| `litellm` | `==1.87.2` | `>=1.109.0` | missing |

Because installing OpenKB's pinned requirements directly would downgrade `openai` and conflict with PageIndex `0.8.13`, Cognira AI keeps upstream integrations behind clean adapter boundaries (`knowledge/openkb_adapter.py` and `knowledge/pageindex_adapter.py`) and runs zero-LLM compatible implementations natively on Windows/CPU.

## Source-Level Findings

### OpenKB (`openkb/`)
- **Core pipeline:** `add_coordinator.py` → `converter.py` (short docs via `markitdown`) or `indexer.py` (long PDFs ≥ 20 pages via `PageIndexClient`) → `agent/compiler.py` (multi-step cached LLM prompt generating summary, concept plan, entity pages, summary rewrite, `index.md`, `log.md`).
- **Query/chat agent:** `agent/query.py` builds an OpenAI Agents SDK `Agent` (`litellm/<model>`) with 3 read tools (`read_file`, `get_page_content`, `get_image`) and `MAX_TURNS = 50`.
- **State management:** `state.py` (`HashRegistry`) stores SHA-256 → metadata JSON on disk with atomic writes (`portalocker` + `atomic_write_json`).
- **Wiki hygiene:** `frontmatter.py` uses line-anchored `\n---` splitting (preventing truncation when `---` appears inside quoted values). `lint.py` validates broken `[[wikilinks]]`, orphans, index sync, and frontmatter YAML; `strip_ghost_wikilinks()` normalizes targets with NFKC, lowercase, `_` → `-`, and strips unresolved brackets.
- **REST API:** `api.py` + `api_helpers.py` expose FastAPI routes (`/api/v1/kbs`, `/api/v1/add`, `/api/v1/query`, `/api/v1/chat`, `/api/v1/kb/config`, graph/pages/documents/output routers) plus SSE streaming.
- **Security observations from actual code:**
  - `require_bearer_token()` in `api_helpers.py` returns immediately (allows unauthenticated access) whenever `OPENKB_API_TOKEN` is unset.
  - Only a single shared bearer token exists — no users, passwords, JWTs, roles, workspace isolation, or document ACLs.
  - Compiled `concepts/` and `entities/` pages merge knowledge across all ingested sources with no permission inheritance.
  - No prompt-injection screening, PII redaction, rate limiting, citation verification loop, or structured retrieval evaluation harness exists.
- **Prompt caching nuance:** `compiler.py` explicitly strips Anthropic `cache_control` markers for non-Anthropic providers (notably Gemini, which fails with HTTP 400).

### PageIndex (`pageindex/`)
- **Two tree modes:** Classic LLM-driven TOC extraction (`page_index_classic.py`) + **PageIndex Flash** (`pageindex/flash/`), which builds hierarchical PDF trees using layout statistics, embedded bookmarks, column/gutter splitting, and heading scoring **without an LLM** when `summary=False, optimize=False`.
- **Markdown indexing:** `page_index_md.py` parses ATX headings and bold standalone headings (skipping fenced code blocks), computes subtree token counts, supports tree thinning, and assigns 4-digit zero-padded `node_id`s (`"0001"`, `"0002"`, ...).
- **Local persistence:** `local_store.py` (`DocStore`) writes `tree.json`, `pages.json`, `doc.json`, and `manifest.json` atomically (`tmp` + `fsync` + `os.replace`) and validates safe IDs (`_is_safe_id`).
- **Windows limitation observed in code:** `DocStore.lock()` imports `fcntl`; on Windows (`ImportError`), it silently yields without acquiring any file lock, leaving concurrent writes unprotected.
- **Flat-tree cap:** `flash/README.md` documents `toc_source` values (`detected`, `bookmarks`, `hybrid`, `pages`, `unreadable`) and notes `FLAT_TREE_MAX_NODES = 10`.

## Running the Original Applications

Full execution of `openkb add` / `openkb query` / `openkb-web` and LLM-backed `pageindex` cloud/local modes requires API keys (`LLM_API_KEY` or `PAGEINDEX_API_KEY`) and installing the conflicting package sets listed above. No paid API keys were provided and no global downgrades were performed, so full upstream CLI execution is documented as **not run locally** while zero-LLM upstream modules (`frontmatter`, `tree_renderer`, `schema`) and sample schemas were executed and verified directly from the clones.
