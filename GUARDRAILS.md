# GUARDRAILS.md — Safety, Security, Data, Licensing & Execution Constraints

## 1. Security Guardrails
- **No Hardcoded Secrets**: Never commit API keys, `SECRET_KEY`, `ENCRYPTION_KEY`, passwords, or PII. Production must fail closed if `SECRET_KEY` is missing or insecure.
- **No Unauthenticated Sensitive Endpoints**: All private data, reports, analytics, WebSockets (`/ws/{user_id}`), and operational endpoints (`/api/currency/refresh`) require verified authentication and tenant/role/object-level authorization.
- **CORS & Headers**: Production CORS must use explicit `CORS_ORIGINS` / `FRONTEND_URL` allowlists—never `allow_origins=["*"]` with `allow_credentials=True`.
- **Proxy Trust**: `X-Forwarded-For` / `Forwarded` headers are only trusted when `TRUSTED_PROXIES` is explicitly configured and matched against the peer IP.
- **SSRF / Webhook Safety**: Outbound webhook URLs must validate scheme (`https` in prod, optional `http` in dev) and reject loopback/link-local/private/metadata IP ranges unless explicitly allowlisted for local testing. Inbound webhooks (Jira/Slack/GitHub) must verify HMAC/signing secrets when configured and reject unsigned payloads in production mode.
- **Token & Session Safety**: Access tokens (`type="access"`) and refresh tokens (`type="refresh"`) must be strictly separated, single-device `active_jti` enforced cleanly without swallowed exceptions, refresh token rotation atomic, TOTP backup codes hashed with bcrypt/SHA-256 + salt, and OTPs/secrets redacted from logs.
- **Demo Accounts**: Demo seed users (`admin1@impactstudio.com`, `pm@impactgrid.com`, `client@impactgrid.com`, etc.) must ONLY be seeded when `ENABLE_DEMO_SEED=true` (development/test/explicit demo), never silently in production.
- **Static Analysis & Code Execution**: Repository intelligence must NEVER execute arbitrary code from analyzed repositories and must NEVER transmit private repository contents to external AI APIs.

## 2. Data, ML & Scientific Guardrails
- **Observed vs. Synthetic Separation**: Synthetic simulation/benchmark records must always carry `is_synthetic=True` and `data_source="synthetic"`; they must NEVER be presented as real-world historical project observations.
- **No Circular Formula Training**: Never train an ML model on outputs of ImpactCalculator and claim it independently predicts real-world impact better than the formula.
- **No Invented Confidence**: Do not output fabricated confidence percentages. Use calibrated prediction intervals when empirically validated, or explicitly labeled assumption-based scenario bounds.
- **Leakage Prevention**: Prevent duplicate, future-target, or same-project leakage using grouped and chronological splits.
- **Production ML Gate**: Experimental models that fail held-out acceptance criteria stay in `research/` / experimental registry and must NOT power production estimates. Deterministic + graph engines always remain the reliable fallback.
- **Model Deserialization**: Never load untrusted `pickle` artifacts from unverified sources; verify SHA-256 checksums and prefer safe JSON/ONNX/joblib within controlled artifact manifests with schema validation.

## 3. Licensing & Publication Guardrails
- Only use public datasets with verified permissive or research-compatible redistribution terms (e.g., PROMISE/NASA MDP public CSVs, public GitHub commit metadata where licensed).
- Never republish third-party pretrained weights under Impact Grid's name.
- Prepare Hugging Face and Kaggle artifacts locally with full model/dataset cards and checksums, and obtain explicit user authorization before uploading publicly.
- Update Hugging Face / Kaggle only on material artifact, schema, evaluation, or licensing/card changes; skip unchanged artifacts. Never change public repository visibility without explicit authorization.

## 4. Operational & Monetary Guardrails
- Free-first architecture: zero mandatory paid APIs or cloud subscriptions.
- Never incur cloud charges without explicit user authorization.
- Never overwrite a live public deployment (`impact-sensei.vercel.app`, `impactsensei-backend.onrender.com`) without staging validation and explicit release approval.
- Never silently drop or recreate existing databases to fix migrations; preserve legacy DB migration compatibility.
