# CDCI local container smoke check (PowerShell)
$ErrorActionPreference = "Stop"
$Api = if ($env:CDCI_API_URL) { $env:CDCI_API_URL } else { "http://127.0.0.1:8000" }
$Web = if ($env:CDCI_WEB_URL) { $env:CDCI_WEB_URL } else { "http://127.0.0.1:3000" }
Write-Host "Checking API health..."
$health = Invoke-RestMethod -Method Get -Uri "$Api/api/health" -TimeoutSec 10
if ($health.status -ne "ok") { throw "API health check did not return status=ok" }
Write-Host "API is healthy: $($health.service)"
Write-Host "Checking dashboard response..."
$response = Invoke-WebRequest -Method Get -Uri $Web -TimeoutSec 20
if ($response.StatusCode -lt 200 -or $response.StatusCode -ge 400) { throw "Dashboard returned HTTP $($response.StatusCode)" }
Write-Host "Dashboard returned HTTP $($response.StatusCode)"
Write-Host "Smoke checks passed. This does not replace a real drawing extraction test."
