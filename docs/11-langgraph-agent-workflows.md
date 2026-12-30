# 11 — LangGraph Agent Workflows

## The 8 Responsibilities (`agents/workflow.py`)
```mermaid
flowchart LR
    S[START] --> Sup["1. Supervisor (Injection + Intent + HITL)"]
    Sup -->|blocked| E[END]
    Sup -->|allowed| Plan["2. Query Planner"]
    Plan --> Rtr["3. Retrieval Router"]
    Rtr --> Res["4. Research Agent"]
    Res -->|graph intent| KG["5. Knowledge Graph Agent"]
    Res -->|compare intent| Cmp["6. Document Comparison Agent"]
    Res -->|standard QA| Gen["7. Response Generator"]
    KG -->|compare| Cmp
    KG -->|else| Gen
    Cmp --> Gen
    Gen --> Ver["8. Evidence Verifier"]
    Ver --> E
```

## Honest Execution Mode Disclosure
In zero-cost local mode, **all 8 nodes execute deterministically** (`execution_mode: "deterministic_local"`). When `COGNIRA_LLM_MODE=openai_compatible` with valid credentials is set, node #7 (`response_generator`) invokes the configured chat-completions endpoint and automatically falls back to `deterministic_local_fallback` on timeout/HTTP error with `fallback_reason` recorded in the trace.

## Windows Safety Pattern
On Windows, raising an unhandled exception inside `AsyncSqliteSaver` can wedge `aiosqlite`'s event loop. Cognira AI validates queries **before** entering the synchronous `SqliteSaver.from_conn_string(...)` context manager and executes blocking graph runs cleanly off the FastAPI event loop via `run_in_threadpool`.

## Privacy & Non-CoT Traces
Each step logs only concise observable actions, tool decisions, latencies, and verification ratios — **never private model reasoning chains**.
