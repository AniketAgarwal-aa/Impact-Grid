# Impact Grid v6.0.0 — Final Release & Cleanup Report

- **Target Release**: `6.0.0` (`release/v6-reengineering`)
- **Workspace**: `/Users/manojagarwal/CODE/Impact-sim/Impact-Grid`
- **Baseline Commit**: `788b6882f312e89fbfe7ae0b884c5fde2e1a671d` (`origin/main`)
- **Pull Request**: https://github.com/AniketAgarwal-aa/Impact-Grid/pull/2
- **Source Preservation**: `/Users/manojagarwal/CODE/Impact-sim/impact-sim` preserved read-only and unmodified; legacy SQLite backups stored locally in gitignored `.local-backups/`.

## 1. Engineering, Security & Supply-Chain Summary

1. **Dependency Vulnerability Remediation & SBOM**:
   - **Python (PyPI)**: Upgraded `fastapi` (`0.166.0`), `starlette` (`1.10.0`), `cryptography` (`51.0.1`), `pillow` (`13.0.0`), `python-multipart` (`0.0.34`), `requests` (`2.34.2`), `anyio` (`4.16.0`), `pydantic` (`2.14.4`), `sqlalchemy` (`2.1.10`), `alembic` (`1.20.1`); replaced `python-jose` + `ecdsa` with `PyJWT` (`2.15.1`); removed unused `authlib`, `aiosmtplib`, `ujson`. OSV.dev batch audit: **0 vulnerabilities** across all 77 installed Python packages.
   - **Frontend (npm)**: Removed unused `xlsx`, `zod`, and `@hookform/resolvers`; upgraded `react-router-dom` to v7 (`@remix-run/router` patched) and ran `npm audit fix`. `npm audit --omit=dev`: **0 critical, 0 high, 3 moderate** (build-time `sucrase -> glob -> minimatch` only).
   - Rebuilt `docs/sbom.json` (`77` Python, `254` npm production components).
2. **Session, WebSocket & Operational Hardening**:
   - In-memory access tokens + `HttpOnly` refresh cookies (`impact_grid_refresh`) with CSRF `Origin` + `X-Requested-With` verification and proactive single-flight hydration.
   - DB-backed SHA-256 `ws_tickets` + 30s periodic WebSocket session revalidation + active `manager.disconnect_user` on logout, password reset, refresh replay, user deactivation, role/company change, and member removal. Single-worker `uvicorn --workers 1` enforced in `Dockerfile.backend` with DB-backed `job_coordination_locks`.
3. **GitHub PR Intelligence, Multi-CR Simulation & Python SDK**:
   - Enhanced `backend/app/engines/github_intel.py` with paginated PR file retrieval (up to 300 files), added/modified/removed/renamed/binary classification, `previous_filename` co-change lookup, multi-language symbol extraction, and sanitized error messages.
   - Added `ScenarioSimulator.simulate_multiple` (`POST /api/scenarios/simulate-multi`) for simultaneous CR impact with shared-module deduplication.
   - Added typed Python SDK (`scripts/impact_grid_sdk.py`).
4. **Multi-Repository Co-Change Research & Metric Correction**:
   - Created `ml/metrics.py` (`dedup_ranked`, `evaluate_ranking`) separating `HitRate@K`, `Recall@K`, `Precision@K`, `MRR@K`, `nDCG@K`, `QueryCoverage`, and `TargetCandidateCoverage` (verified by `backend/tests/test_research_metrics.py`, 5 passed).
   - Expanded `ml/datasets/build_multi_repo_cochange.py` to 4 permissive repositories (`Impact-Grid` MIT, `pallets/click` BSD-3-Clause, `fastapi/fastapi` MIT, `encode/httpx` BSD-3-Clause; `387` filtered `--no-merges` commits, `118` test commits, `target_candidate_coverage = 0.7208`, `sha256: e57895758b9b88f5ed0f630605d3405551141eb6a4696cfeb5977f1eaa06ff06`). `hybrid_temporal_popularity` achieved `QueryCov = 1.0000`, `HitRate@1 = 0.3162`, `MRR@5 = 0.3846`, `nDCG@5 = 0.3061`, `Precision@5 = 0.1613`, and `Recall@5 = 0.2952` (vs `popularity` `Recall@5 = 0.2995`).
   - Added CPM scheduling (`ScenarioSimulator.compute_cpm_schedule`), simultaneous-CR conflict detection (`ScenarioSimulator.detect_change_conflicts`), and statically-linked test-impact ranking (`ranked_tests` in `RepositoryIntelligenceEngine.analyze_local_repository`).
   - Fixed `backend/app/routers/assistant.py` `ImpactAnalysis.cost_breakdown` `AttributeError` uncovered by integration testing, and wired the Multi-Change Simultaneous Impact UI in `src/pages/Scenarios.tsx` + `src/services/api.ts`.
   - Updated `ml/hf_kaggle/kaggle/dataset-metadata.json` (`id: aniketagarwal10aa/impact-grid-se-benchmarks`, `license: other`), `ml/datasets/manifest.json`, and `docs/RESEARCH_PAPER.md` (§6.5).

## 2. Observed Verification Results

| Gate | Command | Observed Result |
| :--- | :--- | :--- |
| Backend Lint & Tests | `ruff check app tests` + `pytest --cov=app --cov-report=term-missing --cov-fail-under=85 -q` | `All checks passed!`, **`68 passed`**, **`85.28%` total coverage** (`--cov-fail-under=85` enforced in `.github/workflows/ci.yml` with pinned `backend/requirements-ci.txt`) |
| Alembic Migrations | `alembic upgrade head` | Passed (`7d9fccdc88d2 -> b8f4a2c1e901 -> c9d1e3f5a702 -> d1e2f3a4b5c6`) |
| Frontend Lint, Types, Tests & Build | `npm run lint && npm run typecheck && npx vitest run --coverage && npm run build` | `0 errors, 0 warnings`, **`28 passed`** (Vitest: `39.59%` stmts / `49.28%` branches; `src/pages` `54.97%`), built in `7.65s` |
| Playwright E2E | `npx playwright test --workers=1 --project=desktop-chrome --project=mobile-chrome` | **`12 passed (58.2s)`** (6 workflows × 2 viewports), zero console/page errors (CI also runs Firefox) |
| Cold / Warm Benchmarks (Mac ARM64) | 15-run p50/p95 | `impact_v6` p50 `0.46 ms` / p95 `0.53 ms`; `monte_carlo_1000` p50 `5.64 ms` / p95 `6.74 ms`; `ml_hybrid` cold `316.95 ms` / warm p50 `7.18 ms` / p95 `7.40 ms`; peak RSS `150.2 MB` |
| Dependency Audits | OSV.dev (PyPI) & `npm audit --omit=dev` | PyPI: **0** hits; npm prod: **0 critical, 0 high, 3 moderate** |
