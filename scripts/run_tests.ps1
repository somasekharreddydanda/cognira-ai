# Cognira AI — Run pytest suite cleanly on Windows
$ErrorActionPreference = "Stop"
$env:PYTHONPATH = (Get-Location).Path
$env:COGNIRA_ENV = "test"
$env:COGNIRA_SECRET_KEY = "local-test-secret-key-0123456789abcdef"
python -m pytest -v
