# Impact Grid (v6.0.0)

Enterprise software change impact prediction, dependency graph propagation, repository intelligence, Monte Carlo scenario simulation, and empirical outcome calibration.

> Previously codenamed **ImpactSensei**. Re-engineered in v6.0.0 with dimensional scientific calculations, multi-tenant authorization, fail-closed security, and verified ML advisories.

## Key Capabilities

- **Impact Engine v6.0 (`v6.0` default + `5.0-legacy` baseline)**: Dimensional person-hours / person-days, Brooks's Law coordination overhead, PERT three-point uncertainty bounds, continuous risk scoring, and reconciled 6-category cost breakdowns.
- **Dependency Graph & SCC Condensation**: NetworkX directed weighted graph with Tarjan strongly connected component condensation (`nx.condensation`), cycle-safe BFS propagation, and an interactive zoom/pan SVG graph + accessible table view.
- **Repository Intelligence**: Read-only Python AST, TypeScript import/complexity regex, and `git log` churn/co-change analysis (`/api/repo-intel/*`).
- **Unified Impact Analysis Studio & Monte Carlo Simulator**: Live pre-submission PERT/graph/similarity preview (`NewAnalysis`), seeded Cholesky-correlated lognormal + Bernoulli dependency-failure simulations with Spearman sensitivity drivers, and Pareto frontier filtering.
- **Empirical Outcomes & Calibration**: Track actual effort, schedule, and cost outcomes against historical estimates; compute MAE, bias, and median calibration multipliers once verified.
- **ML Advisory & Research Governance (`/ml-research`)**: Checksum-verified `scikit-learn` models trained strictly on observed PROMISE/NASA datasets (`effort_cocomo_nasa_v1`, `defect_risk_jm1_v1`) with strict schema guards, TF-IDF historical similarity, and deterministic fallback outside scope.
- **Security & Multi-Tenancy**: JWT access/refresh rotation with replay revocation, logout `active_jti` invalidation, TOTP 2FA + hashed backup codes, SSRF-protected HMAC webhooks, authenticated WebSockets, and company/project isolation.

## Quick Start

### One-Command Development Startup

```bash
# macOS / Linux
./scripts/dev.sh
```

```powershell
# Windows (PowerShell)
.\scripts\dev.ps1
```

Or with Docker Compose:

```bash
docker compose up --build
```

### Demo Accounts (Development Only, `ENABLE_DEMO_SEED=true`)

| Role | Email | Password |
| :--- | :--- | :--- |
| Admin | `admin1@impactstudio.com` | `password` |
| Project Manager | `pm@impactgrid.com` | `password123` |
| Client | `client@impactgrid.com` | `password123` |

## Documentation

- [Architecture & Data Model](docs/ARCHITECTURE.md)
- [Calculations, Graph & Simulation](docs/CALCULATIONS_AND_GRAPH.md)
- [ML Research & Datasets](docs/ML_AND_DATASETS.md)
- [Technical Research Paper (Draft)](docs/RESEARCH_PAPER.md)
- [API & Security Architecture](docs/API_AND_SECURITY.md)
- [User & Admin Guide](docs/USER_AND_ADMIN_GUIDE.md)
- [Testing & Deployment](docs/TESTING_AND_DEPLOYMENT.md)
- [Changelog](CHANGELOG.md)
