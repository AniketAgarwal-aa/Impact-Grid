# Impact Grid v6.0.0 — Final Release Report

- **Release Tag / Version**: `6.0.0` (`release/v6-reengineering`)
- **Workspace**: `/Users/manojagarwal/CODE/Impact-sim/Impact-Grid`
- **Baseline Commit**: `788b6882f312e89fbfe7ae0b884c5fde2e1a671d` (`origin/main`)
- **Source Preservation**: `/Users/manojagarwal/CODE/Impact-sim/impact-sim` preserved read-only and unmodified; legacy SQLite backups stored locally in gitignored `.local-backups/`.

## 1. Engineering & Security Summary

1. **Configuration & Security Hardening**:
   - Added centralized `pydantic-settings` configuration (`backend/app/core/config.py`) with fail-closed production guards for `SECRET_KEY`, `ENCRYPTION_KEY`, and explicit `CORS_ORIGINS`.
   - Fixed `active_jti` revocation enforcement in `backend/app/dependencies.py` so logged-out and replay-revoked access tokens are immediately rejected (`401`).
   - Fixed outbound webhook hostname/IP validation (`backend/app/routers/webhooks.py`) to block private/loopback/link-local SSRF targets while permitting valid external HTTPS hostnames, with Fernet-encrypted secrets and HMAC-SHA256 signing.
   - Added JWT authentication and room authorization to WebSockets (`/ws/{user_id}?token=...`), hashed 2FA backup codes in `TFASecret`, and enforced company/project isolation in `backend/app/services/authz.py`.
2. **Engines & Data Persistence**:
   - Implemented `ImpactEngineV6` (dimensional person-hours/person-days, Brooks's Law coordination, PERT uncertainty bounds, reconciled 6-category cost breakdown) while preserving `5.0-legacy` baseline.
   - Built `DependencyGraphEngine` (`networkx` + Tarjan SCC condensation), `RepositoryIntelligenceEngine` (Python AST / TS / `git log`), `ScenarioSimulator` (seeded Cholesky Monte Carlo + Pareto frontier), and `/api/outcomes/*` empirical calibration.
   - Implemented streaming CSV, XLSX, and PDF exports (`backend/app/services/exports.py`) and Alembic migration `b8f4a2c1e901_v6_schema_and_upgrades.py`.
3. **Frontend & Tooling**:
   - Eliminated all dead stub routers/pages and fixed all ESLint/TypeScript issues (`0 errors, 0 warnings`).
   - Added `ProjectEngineeringInsights` (`Dependency Graph`, `Repo Intelligence`, `Actual Outcomes`) to `ProjectDetail`, fixed `provenance` rendering and `Dashboard` tour cleanup, and added CI/CD (`.github/workflows/ci.yml`), Dockerfiles, `docker-compose.yml`, and cross-platform dev scripts (`scripts/dev.sh`, `scripts/dev.ps1`).

## 2. Observed Verification Results

| Gate | Command | Observed Result |
| :--- | :--- | :--- |
| Backend Lint | `ruff check app tests` | `All checks passed!` (exit 0) |
| Backend Tests & Coverage | `OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 pytest --cov=app --cov-report=term-missing -v` | `32 passed`, `0 warnings`, `80%` total statement coverage (`exports` 100%, `notifications` 100%, `graph`/`simulator` 98%, `impact_v6` 97%) |
| Migrations | `alembic upgrade head` (clean + legacy `.local-backups/`) | Passed (`7d9fccdc88d2 -> b8f4a2c1e901`) |
| Fresh Isolated Check | `/tmp/impact-grid-fresh-check` (`alembic upgrade head` + `pytest`) | `14 passed in 2.68s` |
| Frontend Lint | `npm run lint` | `0 errors, 0 warnings` |
| TypeScript Check | `npm run typecheck` | Passed (exit 0) |
| Frontend Unit Tests | `npm test` (Vitest) | `2` files, `7 passed` |
| Production Build | `npm run build` | Built in `6.90s` |
| End-to-End Tests | `npx playwright test --workers=1 --project=desktop-chrome --project=mobile-chrome` | `6 passed (34.6s)`, zero console/page errors |

## 3. ML Research & Known Limitations

- **Approved Models**: `effort_cocomo_nasa_v1` (156 observed COCOMO81+NASA93 rows; CV MAE `374.66` vs Dummy `610.04`, $R^2 = 0.4291$) and `defect_risk_jm1_v1` (8,907 deduplicated JM1 rows; held-out ROC-AUC `0.7111`, PR-AUC `0.4109`, Brier `0.158`).
- **Explicitly Blocked**: Schedule duration ML and currency cost ML remain blocked due to absence of observed duration and currency labels in public datasets.
- **Note on Backend Coverage**: Overall backend statement coverage is `80%` (core calculation, graph, simulation, ML, and export modules are 80%–100%; remaining uncovered lines are primarily legacy `database.py` seed helpers and external SMTP/Resend network paths).
