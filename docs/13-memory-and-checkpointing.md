# 13 — Memory and Checkpointing

Cognira AI separates **two** kinds of persistence:

1. **Conversational Memory (`conversations` + `conversation_messages` tables):** Stores user-scoped chat threads inside SQLite so employees can browse and resume prior research discussions across restarts. Threads are strictly scoped to `(workspace_id, user_id)`.
2. **LangGraph Execution Checkpoints (`data/langgraph_checkpoints.db` via `SqliteSaver`):** Saves typed `CogniraAgentState` snapshots after every graph node keyed by `thread_id`, enabling run inspection, audit traceability, and future replay/resume.

## Why Separate Them?
UI chat history needs relational indexing and fast paginated reads, whereas LangGraph checkpoints store graph-state deltas used for workflow recovery and step debugging.
