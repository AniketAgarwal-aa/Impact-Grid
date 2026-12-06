# Impact Grid v6.0 — Calculations, Dependency Graph & Simulation

## 1. Impact Engine v6.0 vs. v5.0-legacy

Impact Grid v6.0 replaces unit-less v5 heuristics with dimensionally consistent engineering estimates while retaining `engine_version=5.0` as an explicit legacy baseline (`is_legacy_estimate=True`).

- **Effort (`person_hours` -> `person_days`)**: Computed from canonicalized, deduplicated module base hours (`MODULE_HOURS`), downstream graph propagation, and complexity/stage/priority multipliers, then converted using `8 hours / person-day`.
- **Schedule (`calendar_days`)**: Uses Amdahl parallelizability and Brooks's Law coordination overhead (`alpha = 0.04`) so adding people to a late-stage change yields diminishing returns rather than linear speedup.
- **Cost Reconciliation**: All 6 cost breakdown components (`labor`, `infrastructure`, `third_party`, `documentation`, `training`, `contingency`) reconcile directly to `cost_impact.increase`.
- **Three-Point PERT Bounds**: Optimistic, most-likely, expected (p50), p80, p90, and pessimistic bounds are recorded inside `engine_metadata.uncertainty_bounds` with explicit assumption disclaimers.

## 2. Dependency Graph & SCC Cycle Condensation

`DependencyGraphEngine` (`backend/app/engines/graph_engine.py`) builds two directed weighted graphs via `networkx`:
1. **Project Requirement Graph**: Constructed from explicit `requirement_dependencies` rows (or falls back to architectural module edges if no explicit links exist, reported via `used_fallback_architecture_graph`).
2. **Default Module Architecture Graph**: Models standard cross-module coupling (`authentication`, `api_gateway`, `database`, `payment`, `reporting`, etc.).

To prevent infinite loops or double-counting on cyclic dependencies (`A -> B -> C -> A`), `analyze_graph` computes strongly connected components (`nx.condensation`), evaluates critical path length on the condensed DAG, and runs a cycle-guarded BFS with exponential decay (`decay = 0.72`).

## 3. Correlated Monte Carlo & Pareto Optimization

`ScenarioSimulator` (`backend/app/engines/simulator.py`) executes seeded (`seed=42` default) Cholesky-correlated lognormal draws across scope, coordination, testing overhead, and infrastructure cost, combined with Bernoulli dependency-failure shocks. It outputs:
- Empirical quantiles (`p10`, `p50`, `p90`) for cost, duration, effort, and risk
- Constraint exceedance probabilities (`prob_exceed_budget_limit`, `prob_exceed_timeline_limit`)
- Spearman rank-correlation sensitivity drivers
- Multi-objective Pareto frontier detection (`pareto_frontier`) over `(cost_increase, time_increase, risk_score)`
