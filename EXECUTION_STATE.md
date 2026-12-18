# Impact Grid v6.0.0 — Execution State

- **Active Workspace**: `/Users/manojagarwal/CODE/Impact-sim/Impact-Grid`
- **Frozen Release Branch**: `release/v6-reengineering` (`4160cab`, PR #2 preserved untouched)
- **Active Development Branch**: `develop/advanced-intelligence`
- **Read-Only Source**: `/Users/manojagarwal/CODE/Impact-sim/impact-sim` (untouched)

## Completed Milestones
- [x] Environment audit, safe migration, legacy SQLite backups in `.local-backups/`
- [x] Centralized validated config (`backend/app/core/config.py`), fail-closed prod checks
- [x] Auth/session hardening (JWT `expected_type`, `active_jti` logout & replay revocation, TOTP 2FA + hashed backup codes, authenticated WebSocket `/ws/{user_id}?token=...`)
- [x] Outbound webhook SSRF IP/hostname blocking, encrypted secrets, HMAC verification
- [x] Multi-tenant authorization (`backend/app/services/authz.py`) & idempotent CR approval baseline application
- [x] Impact Engine v6.0 (person-hours/days, Brooks's Law, PERT bounds, cost reconciliation) + `5.0-legacy` baseline
- [x] Dependency Graph Engine (NetworkX + Tarjan SCC condensation) & Repository Intelligence Engine (Python AST / TS / Git)
- [x] Monte Carlo & Pareto Simulator (`backend/app/engines/simulator.py`) & Actual Outcomes Calibration (`/api/outcomes/*`)
- [x] Streaming CSV, XLSX, and PDF exports (`backend/app/services/exports.py`)
- [x] ML Datasets & Evaluation (`effort_cocomo_nasa_v1`, `defect_risk_jm1_v1`, TF-IDF similarity, `/api/ml/*`, local HF/Kaggle bundles)
- [x] Frontend ESLint (0 errors, 0 warnings), TypeScript `tsc --noEmit`, Vite build, `ProjectEngineeringInsights` UI
- [x] Backend `ruff check` + `pytest` (**68/68 passing**, **85.28% coverage**, `--cov-fail-under=85` enforced in CI) + Alembic clean & legacy upgrade verified
- [x] Frontend Vitest unit/component tests (**28/28 passing** with `@vitest/coverage-v8`: `39.59%` stmts / `49.28%` branches; `src/pages` `54.97%`)
- [x] CI/CD (`.github/workflows/ci.yml`: pinned `backend/requirements-ci.txt`, `--cov-fail-under=85`, SHA-256 dataset & artifact checksum checks, `vitest --coverage`, Chromium + Firefox E2E), Dockerfiles, `docker-compose.yml`, `scripts/dev.sh` / `scripts/dev.ps1`, full `docs/` & `CHANGELOG.md`
- [x] Research metric correction (`ml/metrics.py`, `test_research_metrics.py`, frozen `--mode reproduce`/`--mode update` 4-repo `387`-commit co-change dataset + `hybrid_temporal_popularity` ablation, `docs/RESEARCH_PAPER.md` §6.5) + Multi-Change, Conflict & CPM Scheduling UI (`src/pages/Scenarios.tsx`), and Ranked Test Impact UI (`src/components/projects/ProjectEngineeringInsights.tsx`)
- [x] Advanced Intelligence (`develop/advanced-intelligence`): SHA-256 content-hash incremental AST cache (`PARSER_VERSION = 6.1.0`), graph change differencing (`/api/repo-intel/architecture-diff`) & architecture policy engine (`/api/repo-intel/policy-check`), Resource-Constrained RCPSP + cost-of-delay (`/api/scenarios/rcpsp-schedule` + `Scenarios.tsx`), Evidence Assistant BM25 retrieval & prompt-injection sanitization, Hypothesis property-based & differential tests (**72/72 backend tests**, **85.49% coverage**), and `ml/research_advanced_ranking.py` (§6.6)

## Completed Gates
- [x] Playwright E2E desktop + mobile verification (**12/12 passed** across 6 independent workflows on `desktop-chrome` + `mobile-chrome`)
- [x] Isolated PostgreSQL 17 migration (`alembic upgrade head`) + `scripts/verify_postgres.py` (44 tables, FK, Decimal, concurrency, `pg_dump` -> `psql` restore)
- [x] Fresh-checkout verification in `/tmp/impact-grid-fresh-audit`
- [x] Secret scan, `docs/RESEARCH_PAPER.md`, `FINAL_RELEASE_REPORT.md`, `ml/datasets/manifest.json` SHA-256 verification, GitHub push & CI
- [x] `develop/advanced-intelligence` verification: Backend **72/72 passed** (`85.49%` cov), Frontend **28/28 passed** (`39.64%` stmts / `49.28%` branches), Playwright E2E **12/12 passed** (`desktop-chrome` 6/6, `mobile-chrome` 6/6)
