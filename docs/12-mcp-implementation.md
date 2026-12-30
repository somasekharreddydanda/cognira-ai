# 12 — MCP Implementation

## What Is MCP and Why Did We Add It?
The **Model Context Protocol (MCP)** lets external AI agents and IDE clients invoke Cognira AI tools over a standardized typed protocol instead of fragile ad-hoc REST scraping.

## Important SDK v2 Detail
Our environment runs **`mcp 2.3.0`**, where `FastMCP` was renamed to **`MCPServer`** (`from mcp.server.mcpserver import MCPServer`). We also named the package `mcp_server/` (never `mcp/`) so it cannot shadow the installed SDK.

## The 8 Exposed Tools (`mcp_server/server.py`)
1. `list_authorized_documents(user_email, doc_category)`
2. `search_documents(query, user_email, strategy, top_k)`
3. `retrieve_document_section(document_id, page_number, user_email)`
4. `search_knowledge_graph(query, max_hops, user_email)`
5. `compare_document_versions(doc_id_a, doc_id_b, user_email)`
6. `verify_citations(answer_text, authorized_doc_ids_csv, user_email)`
7. `get_document_metadata(document_id, user_email)`
8. `generate_research_report(topic, user_email)`

Every tool resolves an active account via `_resolve_caller()`, enforces workspace + document ACLs identically to FastAPI, returns a consistent JSON envelope (`{ok, tool, data}` or `{ok, tool, error_type, error}`), increments Prometheus counter `cognira_mcp_tool_calls_total`, and writes a PII-redacted audit record.

## Live Demo Command
```powershell
python mcp_server/client_demo.py
```
Verified output: `analyst@cognira.local` listed **108** latest authorized docs (excluding non-latest v1 and admin-only `bfsi-exec-ma-restricted`), retrieved 3 hybrid hits, traversed 12 graph paths, and verified citation precision `1.0`.
