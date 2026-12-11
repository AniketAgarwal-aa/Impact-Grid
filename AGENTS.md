# AGENTS.md — Permanent Coding Agent Instructions for Impact Grid

## 1. Project Identity & Workspace Boundaries
- **Project**: Impact Grid (formerly codenamed ImpactSensei)
- **Target Version**: `6.0.0`
- **Primary Development Workspace**: `/Users/manojagarwal/CODE/Impact-sim/Impact-Grid`
- **Development Branch**: `release/v6-reengineering` (branched from `main` at baseline SHA `788b6882f312e89fbfe7ae0b884c5fde2e1a671d`)
- **Read-Only Reference Copy**: `/Users/manojagarwal/CODE/Impact-sim/impact-sim` — NEVER modify, delete, or restructure this directory.
- **Legacy DB Snapshots**: `.local-backups/` (gitignored; used only for migration & upgrade testing).

## 2. Core Engineering Rules
1. **Truth & Evidence**: Never fabricate test results, ML metrics, deployments, or passing checks. Every status claim must be backed by observed command output or file inspection.
2. **Test Integrity**: Never delete tests, weaken assertions, or ignore failures to pass CI or acceptance gates.
3. **No Fake UI/API Behavior**: Never return synthetic/random numbers for production analytics, never ship dead buttons or stubbed features without honest labeling/handling.
4. **Portability**: All code, scripts, and tests must use relative paths or environment variables—zero hardcoded machine paths, Windows drive letters, or CRLF-only assumptions. Must run cleanly on macOS ARM64 (8 GB RAM), Linux, and Windows.
5. **Resource Discipline**: Local target machine has 8 GB RAM and constrained SSD free space. Keep Python/Node dependencies lean; avoid heavyweight DL runtimes unless strictly justified and within disk/RAM bounds.
6. **Git Discipline**: Commit verified milestones to `release/v6-reengineering`. Never force-push, rewrite public history, or commit `.env`, `.db`, credentials, or `.local-backups/`.
7. **Permanent Milestone-Based Platform Sync Policy**:
   - **GitHub**: Group logically related verified changes into coherent commits (features, security fixes, migrations, research milestones, cleanup, release blockers); push after secret/security checks; inspect remote CI. Never push broken builds or temporary files.
   - **Hugging Face & Kaggle**: Update only when a model, dataset, feature schema, evaluation, or licensing/card documentation materially changes. Never re-upload unchanged weights/datasets after unrelated UI/backend edits.
8. **Durable State**: Keep `EXECUTION_STATE.md`, `REQUIREMENTS_TRACEABILITY.md`, and `DECISIONS.md` updated at every major milestone so work can resume cleanly across sessions.

## 3. Standard Commands (Cross-Platform)
- Backend tests: `cd backend && ../.venv/bin/pytest` (or `pytest` in activated venv)
- Frontend checks: `npm run lint`, `npm run typecheck`, `npm run test`, `npm run build`
- E2E tests: `npx playwright test`
- Alembic migrations: `cd backend && ../.venv/bin/alembic upgrade head`
- Safe cache cleanup: `.venv/bin/python scripts/cleanup.py` (dry-run) or `--execute`

## 4. Architecture & Hygiene Boundaries
- Reuse existing components, engines, and routers before creating new files.
- Never leave ad-hoc root scripts, temporary DBs, or duplicate documentation; update authoritative docs (`README.md`, `docs/`, `FINAL_RELEASE_REPORT.md`) instead.
- `backend/app/core/`: centralized validated config, security, database, logging, exceptions
- `backend/app/engines/`: deterministic math engine (`v5` legacy + `v6` versioned), graph propagation engine, Monte Carlo scenario simulator, repository intelligence, hybrid ML prediction subsystem
- `backend/app/services/`: domain business logic, authorization checks, export generators, notifications/webhooks
- `backend/app/routers/`: thin FastAPI HTTP/WS controllers with Pydantic schemas
- `src/`: React + TypeScript + Vite + Tailwind + Zustand + React Query frontend with one centralized API client (`src/services/api.ts`) and unified WebSocket client (`src/services/websocket.ts`)
