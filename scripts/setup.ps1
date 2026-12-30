# Cognira AI — Windows PowerShell Setup Script
$ErrorActionPreference = "Stop"
Write-Host "Setting up Cognira AI..." -ForegroundColor Cyan
if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "Created .env from .env.example (update COGNIRA_SECRET_KEY before production)."
}
python -m pip install -r requirements.txt
python datasets/generate_bfsi_corpus.py
python scripts/seed_and_benchmark.py
Write-Host "Setup complete! Start server with: .\scripts\start.ps1" -ForegroundColor Green
