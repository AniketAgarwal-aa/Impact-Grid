#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

export OMP_NUM_THREADS=1
export OPENBLAS_NUM_THREADS=1
export ENVIRONMENT="${ENVIRONMENT:-development}"
export ENABLE_DEMO_SEED="${ENABLE_DEMO_SEED:-true}"

if [[ ! -d ".venv" ]]; then
  echo "Creating Python .venv..."
  python3 -m venv .venv
  .venv/bin/pip install --upgrade pip
  .venv/bin/pip install -r backend/requirements.txt numpy scipy scikit-learn networkx fpdf2 openpyxl
fi

if [[ ! -d "node_modules" ]]; then
  echo "Installing Node dependencies..."
  npm install
fi

(
  cd backend
  ../.venv/bin/alembic upgrade head
  exec ../.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 5000 --reload
) &
BACK_PID=$!

cleanup() {
  kill "$BACK_PID" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

echo "Backend started (PID $BACK_PID) on http://127.0.0.1:5000"
echo "Starting Vite frontend on http://127.0.0.1:8080 ..."
npm run dev -- --host 127.0.0.1 --port 8080
