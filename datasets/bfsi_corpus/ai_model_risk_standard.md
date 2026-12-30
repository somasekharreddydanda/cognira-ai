# 1. Model Risk Oversight
SR 11-7 governs validation of statistical and Generative AI systems deployed in banking operations. Every LLM workflow must mitigate model hallucination risk using citation grounding, automated regression gates, and human-in-the-loop approvals.

# 2. Evaluation Thresholds
Minimum production acceptance requires citation precision >= 0.85, Recall@5 >= 0.70 on held-out evaluations, and zero cross-tenant ACL leaks. Owner: Model Risk Management. Review occurs semi-annually.