# Impact Grid v6.0 — User & Admin Guide

## Roles & Capabilities

- **Client**: View assigned projects, submit change requests via the New Analysis wizard, inspect v6.0 impact breakdowns, and collaborate via project/CR comments.
- **Project Manager (PM)**: Create and manage company projects, requirements, dependency links, sprints, approvals (applying approved baselines idempotently once), repository intelligence scans, Monte Carlo simulations, Pareto comparisons, and actual outcome verification.
- **Admin**: Manage companies, users, roles, email/account verification, IP allowlists, encryption key status, system settings, and immutable audit logs.

## Key Workflows

1. **Change Impact Analysis (`/new-analysis` -> `/results/:id`)**: Select a project and requirement, tag affected modules, and run Engine v6.0 for cost, schedule, effort, risk, and PERT uncertainty bounds. Export results as CSV, XLSX, or PDF.
2. **Engineering Intelligence & Outcomes (`/projects/:id`)**: Switch between **Dependency Graph**, **Repo Intelligence**, and **Actual Outcomes** tabs to inspect SCC cycle warnings, scan the workspace codebase, and record/verify actual outcomes for empirical calibration (requires >= 3 verified outcomes).
3. **Monte Carlo & Pareto Optimization (`/scenarios`)**: Run seeded correlated simulations with budget/timeline constraints and evaluate multi-objective Pareto-optimal scenarios.
