# Cognira AI — API & MCP Examples (Windows PowerShell)

## 1. Authenticate (Demo Admin — Local Only)
```powershell
$login = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8080/api/v1/auth/login" `
  -ContentType "application/json" `
  -Body '{"email":"admin@cognira.local","password":"CogniraAdmin!2026"}'
$hdr = @{ Authorization = "Bearer $($login.access_token)" }
```

## 2. Ask the LangGraph Workflow
```powershell
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8080/api/v1/chat" `
  -Headers $hdr -ContentType "application/json" `
  -Body '{"query":"Compare LCR and NSFR ratios between v1 and v2 Basel III policy","strategy":"adaptive","include_non_latest":true}'
```

## 3. Compare All 6 Retrieval Strategies
```powershell
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8080/api/v1/retrieve/compare" `
  -Headers $hdr -ContentType "application/json" `
  -Body '{"query":"Which regulations govern SWIFT and SEPA payments?","top_k":4}'
```

## 4. Run the MCP Tool Demo
```powershell
python mcp_server/client_demo.py
```

## 5. Run the CI Regression Gate
```powershell
python -m evaluation.gate benchmarks/benchmark_results.json
```
