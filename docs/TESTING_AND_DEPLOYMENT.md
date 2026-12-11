# Impact Grid v6.0 — Testing & Deployment Guide

## 1. Local One-Command Startup

- **macOS / Linux**: `./scripts/dev.sh`
- **Windows (PowerShell)**: `./scripts/dev.ps1`
- **Docker Compose**: `docker compose up --build`

## 2. Verification Commands

```bash
# Backend lint, migrations, and pytest with coverage
cd backend
OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 ../.venv/bin/ruff check app tests
OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 ../.venv/bin/alembic upgrade head
OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 ../.venv/bin/pytest --cov=app --cov-report=term-missing -v

# Frontend lint, typecheck, unit tests, and production build
npm run lint
npm run typecheck
npm test
npm run build

# End-to-End Playwright verification (desktop + mobile Chrome)
npx playwright test --project=desktop-chrome --project=mobile-chrome
```

## 3. Production Environment Checklist

Before deploying with `ENVIRONMENT=production`:
1. Set a strong `SECRET_KEY` (>= 32 random bytes) and `ENCRYPTION_KEY` (valid Fernet key).
2. Set `CORS_ORIGINS` to explicit HTTPS frontend origins (never `*`).
3. Set `ENABLE_DEMO_SEED=false` and configure PostgreSQL `DATABASE_URL`.
4. Run `alembic upgrade head` before starting `uvicorn app.main:app`.
