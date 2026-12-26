# Run the app on this machine for manual testing.
#   powershell -ExecutionPolicy Bypass -File scripts\run_local.ps1
# Reads TMS_API_KEY (and any other settings) from .env, which git ignores.
# Opens on http://127.0.0.1:8000/ops ; any username, password below.
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)

if (Test-Path .env) {
    foreach ($line in Get-Content .env) {
        if ($line -match '^\s*([A-Z_]+)\s*=\s*(.*?)\s*$') { Set-Item "env:$($Matches[1])" $Matches[2] }
    }
}
if (-not $env:OPS_PASSWORD) { $env:OPS_PASSWORD = "localtest" }
if (-not $env:DATABASE_URL) { $env:DATABASE_URL = "sqlite:///local.db" }
$env:EVAL_HOOKS = "1"
if (-not $env:MAX_CONTACTS) { $env:MAX_CONTACTS = "100" }        # contact only the first 100 sandbox NDRs
if (-not $env:REMINDER_MINUTES) { $env:REMINDER_MINUTES = "5" }  # short, so the reminder can be seen

Write-Host "Console: http://127.0.0.1:8000/ops  (any username, password: $env:OPS_PASSWORD)"
.\.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
