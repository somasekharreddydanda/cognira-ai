# Cognira AI — Start FastAPI + Web App locally on http://127.0.0.1:8080
$ErrorActionPreference = "Stop"
$env:PYTHONPATH = (Get-Location).Path
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8080
