# Starts NOVA on http://127.0.0.1:8000 (local only).
# First run: creates the virtual environment and installs dependencies.
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
if (-not (Test-Path ".venv")) {
    py -3.12 -m venv .venv
    .\.venv\Scripts\python -m pip install --upgrade pip
    .\.venv\Scripts\python -m pip install -r requirements-dev.txt
}
if (-not (Test-Path ".env")) { Copy-Item ".env.example" ".env"; Write-Host "Created .env - add ADAPTION_API_KEY to enable AI features." }
$env:HF_HUB_DISABLE_SYMLINKS_WARNING = "1"
$env:PYTHONPATH = "backend"
.\.venv\Scripts\python -m uvicorn nova.app:app --host 127.0.0.1 --port 8000
