# Changelog

## [6.0.0] - 2026-12-05

### Added
- **Impact Engine v6.0**: Dimensionally consistent person-hours/person-days, Brooks's Law coordination overhead, PERT three-point uncertainty bounds, and reconciled 6-category cost breakdowns (preserving `5.0-legacy` baseline).
- **Dependency Graph Engine**: NetworkX directed weighted graph with Tarjan SCC cycle condensation and cycle-safe BFS propagation.
- **Repository Intelligence Engine**: Read-only Python AST, TypeScript import/complexity regex, and `git log` churn/co-change analyzer (`/api/repo-intel/*`).
- **Monte Carlo & Pareto Simulator**: Seeded Cholesky-correlated lognormal + dependency failure simulation and Pareto frontier analysis (`/api/scenarios/simulate`, `/api/scenarios/pareto`).
- **Actual Outcomes & Calibration**: Empirical outcome tracking, verification, MAE/bias reporting, and median-ratio calibration (`/api/outcomes/*`).
- **ML Advisory Pipeline**: Reproducible PROMISE/NASA dataset builder, checksum-verified artifact registry (`effort_cocomo_nasa_v1`, `defect_risk_jm1_v1`), TF-IDF similarity, and `/api/ml/*` endpoints.
- **Exports & UI**: Real streaming CSV, XLSX, and PDF exports; `ProjectEngineeringInsights` panel on `ProjectDetail`; Vite/Vitest/Playwright/CI/Docker/dev-script tooling.

### Fixed & Hardened
- Fail-closed production config validation (`SECRET_KEY`, `ENCRYPTION_KEY`, explicit `CORS_ORIGINS`, `TRUSTED_PROXIES`).
- Fixed `active_jti` revocation check on logout and refresh-token replay; fixed outbound webhook SSRF hostname validation; added JWT authentication + room authorization on WebSockets.
- Fixed `ApprovalRequest` Pydantic v2 `ConfigDict`, `fpdf2` `multi_cell` margin wrapping in PDF exports, and eliminated all ESLint errors/warnings across the frontend.
