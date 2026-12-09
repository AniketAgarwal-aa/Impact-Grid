# Impact Grid v6.0.0 — Final Release & Cleanup Report

- **Target Release**: `6.0.0` (`release/v6-reengineering`)
- **Workspace**: `/Users/manojagarwal/CODE/Impact-sim/Impact-Grid`
- **Baseline Commit**: `788b6882f312e89fbfe7ae0b884c5fde2e1a671d` (`origin/main`)
- **Pull Request**: https://github.com/AniketAgarwal-aa/Impact-Grid/pull/2
- **Source Preservation**: `/Users/manojagarwal/CODE/Impact-sim/impact-sim` preserved read-only and unmodified; legacy SQLite backups stored locally in gitignored `.local-backups/`.

## 1. Engineering, Security & Product Summary

1. **Session & WebSocket Security**:
   - Eliminated `localStorage` token storage (`access_token` / `refresh_token`) in `src/services/api.ts`, `src/stores/authStore.ts`, `src/services/websocket.ts`, and `src/hooks/useWebSocket.ts`. Access tokens are held strictly in memory; refresh tokens are rotated via `HttpOnly` (`SameSite=Lax` dev / `SameSite=None; Secure` prod) cookies (`impact_grid_refresh`) with CSRF `Origin` + `X-Requested-With` verification and proactive single-flight hydration on page reload.
   - Moved WebSocket single-use connection tickets to DB-backed SHA-256 hashed records (`ws_tickets` via Alembic `d1e2f3a4b5c6`) and added active WebSocket disconnection (`manager.disconnect_user`) on logout, password reset, refresh replay, user deactivation, role/company change, and project member removal.
2. **Operational Coordination & Supply Chain**:
   - Added DB-backed scheduler job leases (`job_coordination_locks` via `backend/app/services/coordination.py`) to prevent duplicate background job execution across workers.
   - Removed unused `xlsx` npm dependency (eliminating SheetJS prototype pollution / ReDoS), generated `docs/sbom.json` (`77` Python, `265` npm production components), and ran full git history secret scan (`0` hits).
3. **GitHub Repository & PR Intelligence + Product Completeness**:
   - Added authenticated GitHub REST API v3 integration (`backend/app/engines/github_intel.py`, `backend/app/routers/repo_intel.py`, `ProjectEngineeringInsights.tsx`) supporting `owner/repo` registration, encrypted per-project PAT storage, branch/PR listing, and PR impact analysis distinguishing directly modified files, structural dependencies, co-change associations, impacted modules/tests, and explicit static limitations.
   - Added XLSX requirement import (`openpyxl`, bounded 512 KB / 500 rows) to `POST /api/twin/projects/{project_id}/requirements/import`, CSV/JSON scenario export (`GET /api/scenarios/export`), expanded `scripts/impact_grid_cli.py`, and optional `.github/workflows/impact-grid-pr.yml`.
4. **Dataset Rights & Co-Change Research**:
   - Updated `ml/datasets/RIGHTS_MANIFEST.json` (`v1.1.0`) and `ml/hf_kaggle/huggingface/dataset/README.md` to remove blanket `CC-BY-4.0` from third-party PROMISE datasets (`cocomo81`, `desharnais`) and document source-by-source redistribution/attribution terms.
   - Created `ml/datasets/build_cochange_dataset.py` (`impact_grid_cochange_observed.csv`, 28 filtered commits, MIT) and evaluated chronological co-change frequency (`Recall@5 = 0.0`, `MRR@5 = 0.0` vs popularity `0.1111`), documenting the negative small-sample finding that validates AST/graph analysis as primary.

## 2. Observed Verification Results

| Gate | Command | Observed Result |
| :--- | :--- | :--- |
| Backend Lint | `ruff check app tests` | `All checks passed!` (exit 0) |
| Backend Tests & Coverage | `OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 pytest --cov=app --cov-report=term-missing -q` | `44 passed in 83.31s`, `80%` total coverage, `0` warnings |
| Alembic Migrations | `alembic upgrade head` | Passed (`7d9fccdc88d2 -> b8f4a2c1e901 -> c9d1e3f5a702 -> d1e2f3a4b5c6`) |
| Frontend Lint & Types | `npm run lint && npm run typecheck` | `0 errors, 0 warnings` |
| Frontend Unit Tests | `npm test` (Vitest) | `2` files, `9 passed` |
| Production Build | `npm run build` | Built in `9.02s` (`index` `239.88 kB` / `76.41 kB` gzip) |
| Playwright E2E | `npx playwright test --workers=1 --project=desktop-chrome --project=mobile-chrome` | `6 passed (2.0m)`, zero 401s, zero console/page errors |
| Benchmarks (Mac ARM64) | Python engine & ML timing | `impact_v6` `14.64 ms`, `monte_carlo_1000` `72.51 ms`, `repo_scan(241)` `4.75 s`, `ml_hybrid` `1.41 s`, peak RSS `111.3 MB` |
| Safe Cleanup Utility | `.venv/bin/python scripts/cleanup.py --execute` | `86` cache/temp targets removed (`2,350.8 KB`) |
