"""Working in-process MCP client demonstration invoking Cognira's 8 typed tools."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mcp_server.server import (
    get_document_metadata,
    list_authorized_documents,
    search_documents,
    search_knowledge_graph,
    verify_citations,
)


def main() -> None:
    print("=== Cognira AI MCP Tool Demo (RBAC-Enforced) ===")
    listed = json.loads(list_authorized_documents(user_email="analyst@cognira.local"))
    print(f"1. list_authorized_documents -> ok={listed['ok']}, count={listed.get('data', {}).get('count', 0)}")

    searched = json.loads(search_documents(query="Liquidity Coverage Ratio Basel III minimum", user_email="analyst@cognira.local", strategy="adaptive", top_k=3))
    hits = searched.get("data", {}).get("results", [])
    print(f"2. search_documents -> ok={searched['ok']}, strategy={searched.get('data', {}).get('strategy_selected')}, hits={len(hits)}")

    graph = json.loads(search_knowledge_graph(query="Basel III LCR RBI", max_hops=2, user_email="analyst@cognira.local"))
    print(f"3. search_knowledge_graph -> ok={graph['ok']}, paths={len(graph.get('data', {}).get('paths', []))}")

    if hits:
        did = hits[0]["document_id"]
        meta = json.loads(get_document_metadata(document_id=did, user_email="analyst@cognira.local"))
        print(f"4. get_document_metadata({did}) -> ok={meta['ok']}, title={meta.get('data', {}).get('title')}")
        ver = json.loads(verify_citations(answer_text=f"LCR minimum is 100% [{did} p.1].", authorized_doc_ids_csv=did, user_email="analyst@cognira.local"))
        print(f"5. verify_citations -> precision={ver.get('data', {}).get('citation_precision')}")


if __name__ == "__main__":
    main()
