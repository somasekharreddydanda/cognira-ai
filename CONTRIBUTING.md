# Contributing to Cognira AI

Thank you for your interest in contributing!

## Local Setup (Windows PowerShell)
```powershell
git clone https://github.com/somasekharreddydanda/cognira-ai.git
cd cognira-ai
.\scripts\setup.ps1
.\scripts\run_tests.ps1
```

## Contribution Standards
1. **No fabricated benchmarks or fake LLM claims:** Any metric added to docs or `benchmarks/` must be reproduced by running `scripts/seed_and_benchmark.py` or `pytest`.
2. **Preserve security invariants:** Every retrieval path, wiki view, graph traversal, cache lookup, and MCP tool MUST enforce `backend.security.rbac.can_access_document()`.
3. **Zero confidential data:** Never submit real customer data, proprietary code, or API keys.
4. **Tests required:** Run `pytest` and `python -m evaluation.gate benchmarks/benchmark_results.json` before opening a pull request.
