# Impact Grid v6.0 — API Contracts & Security Architecture

## 1. Authentication & Session Security

- **Access & Refresh JWTs**: Access tokens include `type="access"` and a per-session `jti`. `POST /api/auth/refresh` rotates both access and refresh tokens; reusing a rotated or revoked refresh token immediately invalidates `UserSession` rows and clears `active_jti`, revoking all active access tokens for that user.
- **Logout Invalidation**: `POST /api/auth/logout` deletes `UserSession` rows and clears `active_jti`, immediately rejecting subsequent requests with the logged-out access token (`401`).
- **TOTP 2FA**: `POST /api/auth/2fa/setup`, `/verify`, `/disable` store secrets in `TFASecret` and hash one-time backup codes with SHA-256.
- **WebSocket Auth**: `/ws/{user_id}?token=<access_jwt>` validates JWT signature, `type="access"`, `active_jti`, and room authorization before accepting frames.

## 2. Multi-Tenant Authorization & SSRF Protection

- **Tenant Boundaries**: `backend/app/services/authz.py` enforces company and project-assignment isolation on projects, requirements, dependencies, change requests, analyses, scenarios, exports, graphs, repository snapshots, and actual outcomes.
- **Outbound Webhooks**: `validate_outbound_webhook_url` rejects non-HTTPS schemes (in production) and blocks loopback (`127.0.0.0/8`, `::1`), link-local (`169.254.0.0/16`), and RFC1918 private networks (`10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`). Secrets are encrypted at rest via Fernet (`app/utils/encryption.py`) and payloads are signed with `HMAC-SHA256`.

## 3. Core API Groups

- `/api/auth/*` — Authentication, registration, email verification, password reset, TOTP 2FA
- `/api/projects/*`, `/api/requirements/*` — Projects, members, requirements, explicit dependency edges
- `/api/analyze`, `/api/analyses/*` — Impact Engine v6.0/v5.0 execution & CSV/XLSX/PDF export
- `/api/change-requests/*` — Submission, idempotent baseline-once approval, rejection
- `/api/scenarios/*` — Saved scenarios, comparison, Monte Carlo simulation, Pareto frontier
- `/api/graph/project/{id}`, `/api/repo-intel/*` — Graph propagation & read-only codebase inspection
- `/api/outcomes/*` — Actual outcome recording, verification, empirical calibration
- `/api/ml/*` — Registry, evaluation metrics, TF-IDF similarity, hybrid prediction
- `/api/admin/*` — Users, companies, audit logs, IP whitelist, encryption rotation, system settings
