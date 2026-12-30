# 22 — Limitations and Future Improvements

## Honest Known Limitations
1. **Deterministic Local Synthesis:** Default mode is extractive (grounded, zero hallucination, `$0.00` cost), not a generative frontier LLM. Complex paraphrased synthesis improves when connecting an external OpenAI-compatible or Bedrock model.
2. **Local Embeddings:** `_LocalTfidfSVD` captures latent lexical co-occurrence well on BFSI terminology but does not match dense neural models (e.g., BGE-M3) on heavy cross-lingual or deep paraphrase queries.
3. **Synthetic Benchmark Optimism:** 96 of 110 corpus docs are templated synthetic files containing unique control codes; real-world noisy PDFs will score lower than `0.97–0.997`.
4. **OCR Not Installed:** Scanned image-only PDFs emit an explicit warning noting Tesseract is not configured locally.
5. **Single-Node Rate Limiter / In-Memory Index:** Production multi-replica deployments require Redis for rate limiting/cache and `pgvector` + Neo4j for shared distributed storage.
6. **Docker & Terraform Not Runtime-Verified:** Container and AWS IaC files are statically authored because Docker/Terraform/AWS credentials are absent locally.
7. **Deterministic PageIndex vs. LLM Tree Search:** Without an LLM reasoning step, PageIndex scored `0.662` Recall@5 on short templated docs.
8. **Static HTML/ES2022 Frontend:** Chosen because `node`/`npm` are unavailable locally; migrating to React + TypeScript + Vite is straightforward once Node is installed.

## High-Impact Next Improvements
- Connect a local Ollama model (zero API cost) or Bedrock Claude adapter for genuine generative synthesis & LLM-assisted PageIndex tree search.
- Add `sentence-transformers` / `pgvector` optional backend for semantic dense retrieval benchmarks on messy real-world PDFs (e.g. public SEC 10-K filings / Federal Reserve reports).
- Add OIDC/SSO integration, Redis-backed rate limiting, and Playwright automated CI E2E tests.
- Add real Tesseract OCR fallback for scanned PDFs.
