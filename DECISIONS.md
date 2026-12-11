# DECISIONS.md — Architecture & Engineering Decision Log

## ADR-001: Target Workspace & Branching Strategy
- **Date**: 2026-12-05
- **Context**: Original Windows-origin repository copied to `/Users/manojagarwal/CODE/Impact-sim/impact-sim` (read-only reference). GitHub remote `https://github.com/AniketAgarwal-aa/Impact-Grid.git` has `main` at `788b6882f312e89fbfe7ae0b884c5fde2e1a671d`.
- **Decision**: Cloned fresh repository to `/Users/manojagarwal/CODE/Impact-sim/Impact-Grid` on internal SSD and branched `release/v6-reengineering` from `main`.
- **Rationale**: Eliminates Windows CRLF/filemode noise (all 88 unstaged diffs in copied folder were purely CRLF + fileMode), preserves full Git history, and keeps the reference copy untouched.

## ADR-002: Preserve Core Tech Stack & Unify Version to 6.0.0
- **Date**: 2026-12-05
- **Decision**: Retain React 18 + TypeScript + Vite + Tailwind + Radix UI + Zustand + TanStack React Query on frontend, and FastAPI + SQLAlchemy 2.0 + Alembic + SQLite/PostgreSQL on backend. Reconcile mismatched `1.0.0` / `5.0` / `5.1.0` strings to `6.0.0` across package metadata, FastAPI app, API responses, and documentation.

## ADR-003: Dual-Version Calculation Architecture (Legacy v5 Baseline + Scientific v6 Engine)
- **Date**: 2026-12-05
- **Context**: Existing `ImpactCalculator` (`v5.0`) mixes time/team-size scaling (`time_impact` scales linearly *up* with `team_size`, conflates calendar days and person-days, sums arbitrary surcharges, hardcodes `confidence_score`, and truncates static adjacency lists at 6 items).
- **Decision**: Preserve `ImpactCalculatorV5` (`calculation_version="5.0-legacy"`) as an explicit reproducible baseline for side-by-side comparison and migration compatibility, and introduce `ImpactEngineV6` (`calculation_version="6.0"`) grounded in dimensional consistency (person-hours -> team-capacity calendar days with Brooks's Law coordination overhead, explicit COCOMO-II-inspired effort scaling + PERT three-point uncertainty, graph-derived blast radius, and calibrated/assumption-tagged ranges).

## ADR-004: Lightweight CPU-Compatible ML & Resource Constraints
- **Date**: 2026-12-05
- **Context**: Target Mac has Apple Silicon ARM64, 8 GB RAM, and ~3.2-4.4 GB free SSD space.
- **Decision**: Use lightweight CPU-native libraries (`numpy`, `scipy`, `scikit-learn`, `networkx`) rather than heavy multi-GB deep learning frameworks. Use existing `/Applications/Google Chrome.app` for Playwright browser verification (`channel="chrome"`) to avoid downloading redundant multi-hundred-MB browser binaries.

## ADR-005: Legacy Alembic Schema Migration Strategy
- **Date**: 2026-12-05
- **Context**: Legacy `impact_sensei.db` snapshots have 32 tables created via `Base.metadata.create_all` and NO `alembic_version` table; the existing single Alembic revision `7d9fccdc88d2` is an empty `pass` stub.
- **Decision**: Create an idempotent baseline + v6 upgrade Alembic migration path that safely inspects existing tables/columns, stamps or upgrades legacy SQLite/PostgreSQL schemas without destructive drops, and initializes clean databases cleanly via `alembic upgrade head`.
