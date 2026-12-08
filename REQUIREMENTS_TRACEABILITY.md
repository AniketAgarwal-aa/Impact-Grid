# Impact Grid v6.0.0 — Requirements Traceability Matrix

| Area | Requirement / Capability | Implementation | Verification |
| :--- | :--- | :--- | :--- |
| Auth & Sessions | JWT rotation, replay revocation, logout `active_jti` check | `backend/app/auth.py`, `dependencies.py`, `routers/auth.py` | `test_refresh_token_rotation_and_replay_revocation`, `test_logout_revokes_active_access_token` |
| 2FA (TOTP) | Setup, verify, hashed backup codes, disable | `backend/app/routers/tfa.py` | `test_2fa_setup_verify_backup_code_login_and_disable` |
| Multi-Tenancy | Company & project isolation across REST & WS | `backend/app/services/authz.py`, `routers/websocket.py` | `test_cross_tenant_project_graph_and_cr_isolation`, `test_websocket_requires_jwt_and_enforces_room_auth` |
| SSRF & Webhooks | Private IP / hostname blocking, encrypted secrets, HMAC | `backend/app/routers/webhooks.py`, `utils/encryption.py` | `test_webhook_ssrf_blocking_and_hmac_verification` |
| Impact Engine v6.0 | Dimensional effort, Brooks's Law, PERT, cost reconciliation | `backend/app/engines/impact_v6.py`, `calculators.py` | `test_v6_vs_v5_dimensional_and_reconciliation_invariants`, `test_impact_v6_property_invariants` |
| Dependency Graph | NetworkX graph, Tarjan SCC cycle condensation, BFS | `backend/app/engines/graph_engine.py`, `routers/repo_intel.py` | `test_dependency_graph_scc_cycle_condensation` |
| Repo Intelligence | Read-only Python AST, TS regex, git churn/co-change | `backend/app/engines/repo_intel.py`, `routers/repo_intel.py` | `test_repo_intel_scans_workspace_codebase` |
| Simulation & Pareto | Seeded Cholesky Monte Carlo + Pareto frontier | `backend/app/engines/simulator.py`, `routers/scenarios.py` | `test_monte_carlo_determinism_and_pareto_frontier` |
| CR & Outcomes | Idempotent approval baseline, rejection safety, calibration | `backend/app/routers/change_requests.py`, `routers/outcomes.py` | `test_cr_approval_idempotency_rejection_outcomes_and_exports` |
| Exports | Real CSV, XLSX, PDF downloads | `backend/app/services/exports.py`, `routers/analysis.py`, `reports.py` | `test_cr_approval_idempotency_rejection_outcomes_and_exports` |
| ML Advisory | Checksummed models, strict JM1 schema guard, 5-seed + bootstrap CI, `/ml-research` UI | `ml/train_and_evaluate.py`, `hybrid_predictor.py`, `routers/ml.py`, `src/pages/MLResearch.tsx` | `test_ml_registry_evaluation_similarity_and_hybrid_prediction`, `test_hybrid_predictor_refuses_incomplete_jm1_schema` |
| Migrations & PG | Clean init, legacy SQLite upgrade, PostgreSQL 14 operational check | `backend/alembic/versions/b8f4a2c1e901_v6_schema_and_upgrades.py`, `scripts/verify_postgres.py` | `test_alembic_clean_and_legacy_backup_upgrade`, `verify_postgres.py` |
| Digital Twin & Req Intel | Immutable snapshots, diffing, stale detection, req quality & CSV/JSON import | `backend/app/routers/digital_twin.py`, `engines/requirement_intel.py`, `ProjectEngineeringInsights.tsx` | `test_digital_twin_req_quality_import_pr_assistant_and_portfolio` |
| PR Intel & Portfolio | Diff/symbol/test/co-change PR analysis & tenant-isolated portfolio summary | `backend/app/routers/repo_intel.py`, `routers/analytics.py` | `test_digital_twin_req_quality_import_pr_assistant_and_portfolio` |
| Evidence Assistant & CLI | Read-only cited assistant, developer CLI, safe cleanup utility | `backend/app/routers/assistant.py`, `scripts/impact_grid_cli.py`, `scripts/cleanup.py` | `test_digital_twin_req_quality_import_pr_assistant_and_portfolio` |
| Frontend & E2E | React 18 UI, Interactive SVG Graph, Studio Preview, Vitest (9), Playwright (6) | `src/pages/*`, `src/components/projects/InteractiveDependencyGraph.tsx` | `npm run lint`, `npm run typecheck`, `npm test`, `npm run build`, `e2e/impact-grid.spec.ts` |
