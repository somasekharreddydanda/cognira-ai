# Optional AWS Deployment Architecture (Blueprint Only)

Cognira AI runs locally on CPU with zero cloud costs. For regulated enterprise production deployments, the recommended target architecture maps cleanly onto managed AWS services (not provisioned by this repository):

```mermaid
flowchart LR
    Users["Enterprise Users (SSO / OIDC)"] --> ALB["AWS ALB + WAF (TLS 1.3)"]
    ALB --> ECS["ECS Fargate (Cognira FastAPI + SPA)"]
    ECS --> RDS["RDS PostgreSQL 16 + pgvector"]
    ECS --> S3["S3 (Encrypted Raw Uploads & Wiki Snapshots)"]
    ECS --> ElastiCache["ElastiCache Redis (Rate Limit + Cache)"]
    ECS --> Secrets["AWS Secrets Manager (JWT Key / LLM Keys)"]
    ECS --> CW["CloudWatch Logs + Alarms + Prometheus"]
    ECS --> Bedrock["Optional Amazon Bedrock / External LLM"]
```

## Estimated Monthly Planning Cost (Illustrative Assumptions, ap-south-1)
- Small PoC (1 ECS Fargate task 0.5 vCPU/1 GB, RDS `db.t4g.micro`, S3 < 10 GB, minimal CloudWatch): **~$35–$55 / month** (excluding optional LLM token usage).
- Zero-cost local mode (SQLite + deterministic_local): **$0.00 / month**.
