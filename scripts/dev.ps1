$ErrorActionPreference = "Stop"

$RootDir = Split-Path -Parent $PSScriptRoot
Set-Location $RootDir

$env:OMP_NUM_THREADS = "1"
$env:OPENBLAS_NUM_THREADS = "1"
if (-not $env:ENVIRONMENT) { $env:ENVIRONMENT = "development" }
if (-not $env:ENABLE_DEMO_SEED) { $env:ENABLE_DEMO_SEED = "true" }

if (-not (Test-Path ".venv")) {
  python -m venv .venv
  .\.venv\Scripts\pip install --upgrade pip
  .\.venv\Scripts\pip install -r backend\requirements.txt numpy scipy scikit-learn networkx fpdf2 openpyxl
}

if (-not (Test-Path "node_modules")) {
  npm install
}

Push-Location backend
..\.venv\Scripts\alembic upgrade head
$backendProc = Start-Process -FilePath "..\.venv\Scripts\uvicorn.exe" -ArgumentList "app.main:app --host 127.0.0.1 --port 5000 --reload" -PassThru
Pop-Location

try {
  npm run dev -- --host 127.0.0.1 --port 8080
} finally {
  if ($backendProc -and -not $backendProc.HasExited) {
    Stop-Process -Id $backendProc.Id -Force
  }
}
