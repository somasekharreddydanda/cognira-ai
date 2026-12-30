# 19 — Deployment

## Local Windows PowerShell (Zero Cost — Verified)
```powershell
cd cognira-ai
.\scripts\setup.ps1
.\scripts\start.ps1
# Open http://127.0.0.1:8080/
```

## Docker / Docker Compose (Reference Config — Not Executed Locally)
```powershell
docker compose up --build
# Optional enterprise profile (Postgres+pgvector, Neo4j, Redis):
docker compose --profile enterprise up --build
```
Note: Docker is not installed on the authoring Windows host, so `infrastructure/Dockerfile` and `docker-compose.yml` are statically authored reference configurations.

## Optional AWS Production Blueprint
See `infrastructure/aws/architecture.md` and `infrastructure/aws/main.tf` (S3 SSE-AES256, ECS Fargate, RDS PostgreSQL 16 + pgvector, ElastiCache Redis, Secrets Manager, CloudWatch). **Do not run `terraform apply` without budget approval.**
