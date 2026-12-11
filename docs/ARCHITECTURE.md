# Impact Grid v6.0 — System Architecture

Impact Grid is a multi-tenant software change impact prediction, dependency graph propagation, repository intelligence, and scenario simulation platform.

## System Topology

```mermaid
flowchart LR
    UI["React 18 + Vite + Tailwind + Zustand"] -->|REST /api/*| API["FastAPI Backend"]
    UI -->|WS /ws/:user_id?token=JWT| WS["Authenticated WebSocket Manager"]
    API --> AUTH["JWT + Replay-Protected Refresh + TOTP 2FA"]
    API --> AUTHZ["Tenant & Project Authorization (authz.py)"]
    API --> ENG["Impact Engine v6.0 + v5.0-legacy"]
    ENG --> GRAPH["NetworkX Dependency Graph + SCC Condensation"]
    ENG --> REPO["Read-Only Repo Intelligence (Python AST / TS / Git)"]
    API --> SIM["Correlated Monte Carlo & Pareto Simulator"]
    API --> ML["ML Advisory Registry (COCOMO/NASA, JM1 Defect Risk, TF-IDF)"]
    API --> DB["SQLAlchemy 2.0 + Alembic (SQLite dev / PostgreSQL prod)"]
    API --> EXP["Streaming Exports (CSV / XLSX / PDF)"]
```

## Multi-Tenant Data Model (ER Overview)

```mermaid
erDiagram
    Company ||--o{ User : employs
    Company ||--o{ Project : owns
    User ||--o{ ProjectAssignment : assigned_to
    Project ||--o{ ProjectAssignment : has
    Project ||--o{ Requirement : contains
    Requirement ||--o{ RequirementDependency : links
    Requirement ||--o{ ChangeRequest : tracks
    ChangeRequest ||--o{ ImpactAnalysis : produces
    ImpactAnalysis ||--o{ Scenario : saves
    ChangeRequest ||--o{ ActualOutcome : records
    Project ||--o{ RepositorySnapshot : captures
```

## Key Architectural Boundaries

- **Core Configuration (`backend/app/core/config.py`)**: Centralized `pydantic-settings` validation. Production mode fails closed if `SECRET_KEY`, `ENCRYPTION_KEY`, or explicit `CORS_ORIGINS` are missing or insecure.
- **Authorization (`backend/app/services/authz.py`)**: Enforces company and project-assignment isolation across all project, requirement, graph, outcome, scenario, and report endpoints.
- **Calculation Facade (`backend/app/calculators.py`)**: Routes default `v6.0` requests to `ImpactEngineV6` and explicit legacy `v5` requests to `ImpactCalculatorV5`.
- **Persistence & Migrations (`backend/app/database.py`, `backend/alembic/`)**: All 36 tables are managed via Alembic migrations (`7d9fccdc88d2` -> `b8f4a2c1e901`), supporting both clean initialization and non-destructive legacy SQLite upgrades.
