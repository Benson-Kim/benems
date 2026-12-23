# BeneMS Phase 0 & Phase 1 Remediation Plan

Stack: **Python 3.13 server with a relational database that supports row-level security · React 19 · Vite 8 · TypeScript 6** (single origin per `docs/adr/BMS-001-react-front-end-on-one-origin.md`).

> **Scope:** Complete and verify Phase 0 (CI/hygiene, UI security, `AuthorizationContext` wiring, ADR-033 governance UI) and Phase 1 (layered server foundation, fail-closed settings, browser-only sign-in with MFA, row-level security and WORM audit, health probes, OpenAPI 3.1 contract) before beginning Phase 2+ domain apps. `docs/SECURITY_AND_BACKEND_PLAN.md` remains intact.

---

## 1. Confirmed Phase 0 Findings

| Area | Finding | Location |
| --- | --- | --- |
| CI / Mypy | `monkeypatch.setattr("check_contracts.shutil.which", ...)` triggers `[attr-defined]` under strict mypy | `scripts/test_check_contracts.py:152` |
| Semgrep | Missing RSC package check on manifests, `SafeString` Python rule, and DOM HTML sinks (`outerHTML`, `insertAdjacentHTML`, `document.write`) | `.semgrep/benems.yml` |
| Gitignore | Missing `*.sqlite3`, `db.sqlite3`, `playwright-report/`, `test-results/` | `.gitignore` |
| Privacy | Projection distinguishes `'Below threshold'` vs `'Protects another cell'`, leaking cell counts via inference | `ui/src/lib/publicProjection.ts`, `ui/src/pages/PublicProjection.tsx` |
| Export safety | `toWordHtml()` lacks spreadsheet formula-prefix neutralization (`=`, `+`, `-`, `|`, `@`, tab, CR) | `ui/src/lib/download.ts` |
| Reports authz | `RPT-01..06` downloads lack `export.request` permission, step-up MFA, and school-scope filtering | `ui/src/lib/reports.ts`, `ui/src/pages/Reports.tsx` |
| Permissions | Production callers omit 3rd `AuthorizationContext` arg; implicit `System Admin` safeguarding bypass; missing explicit self-service actions; `grantExpiresAt` not enforced | `ui/src/lib/permissions.ts` & callers |
| Unguarded mutations | Self-service, profile/family/education/history purges, and exports lack explicit actor/permission checks and preview-mode blocks | `surveys.ts`, `transcripts.ts`, `messages.ts`, `exports.ts`, `beneficiaryProfileStore.ts`, `familyStore.ts`, `educationStore.ts`, `statusHistory.ts` |
| Search scope | `GlobalSearchModal` relies on `isSchoolInScope`, breaking roles without `Schools` access | `ui/src/components/layout/GlobalSearchModal.tsx:81` |
| API client | TOCTOU `GET`-before-`PUT`/`DELETE`, no HTTP `412 -> ConflictError`, regenerates `Idempotency-Key`, client-stamps `version`/`edited`/`id`, accepts empty `baseUrl` | `ui/src/lib/apiClient.ts` |
| Mock store | Sync methods do not throw in API mode; `resetMockData()` unguarded in API mode | `ui/src/lib/mockStore.ts` |
| Fallback PII | `beneficiaryProfileStore` falls back to hardcoded John Kamau record | `ui/src/lib/beneficiaryProfileStore.ts` |
| Sign-out elevation | `setViewAs(null)` on sign-out reverts session back to `'System Admin'` | `ui/src/lib/session.ts`, `ui/src/components/layout/Header.tsx` |
| Auth UI stubs | All 5 auth pages are stubs; missing `StepUpMfaModal`, recovery code copy/download, and rich `AccessDenied` | `ui/src/pages/AuthPages.tsx`, `ui/src/pages/AccessDenied.tsx`, `ui/src/components/portal/RequireRole.tsx` |

## 2. Confirmed Phase 1 Server and Sign-in Library Traps

1. **The sign-in library's MFA secret encryption is a plaintext no-op by default.** `BenemsMFAAdapter` (in `apps/identity/accounts.py`) encrypts with `MultiFernet` keyed by `MFA_ENCRYPTION_KEYS`.
2. **The default client list includes the token ("app") client**, whose routes skip CSRF. Only the browser client with session tokens is configured, and Semgrep refuses the token client.
3. **TOTP replay prevention and rate limits use the default cache.** Production uses the shared database cache table `platform_cache`, so every worker sees the same state.
4. **Client-IP extraction raises (500) when the forwarded chain is shorter than `TRUSTED_PROXY_COUNT`.** `apps.platform.services.ratelimit.extract_client_ip` never raises.
5. **Sign-in routes are mounted under `/api/v1/auth/`** and pruned to an allow-list (`AUTH_ROUTES` in `config/urls.py`): session, login, reauthentication, password reset and change, and authenticator management. Signup, login codes, phone and self-service email change are not served.
6. **The sign-in library's account middleware is required** and is registered.
7. **`DEFAULT_FROM_EMAIL`** is bound to `SES_FROM_ADDRESS` in production.
8. **Health probes are exempt from the HTTPS redirect** (`/health/`, `/health/live`, `/health/ready`).
9. **Secret and key validation:** settings refuse placeholders, short keys and the publicly known derived development keys; `verify.ps1` generates valid throwaway Fernet keys. The secret key is read from `BENEMS_SECRET_KEY`.
10. **Session lifetime:** `SESSION_COOKIE_AGE = 86400`, tiered idle/absolute limits (`1200s/28800s` privileged, `3600s/86400s` standard) in `UserSession`, enforced by `SessionSecurityMiddleware`.
11. **Row-level security with pooled connections:** only transaction-local `set_config(..., true)` inside a transaction, `NULLIF(current_setting(..., true), '')::uuid`, no per-request atomic wrapping, and a check that no transaction outlives a request.

---

## 3. Layered Server Architecture

```text
HTTP Request
  -> Middleware (see the order below)
  -> API layer (apps/<feature>/api/{views,schemas,decorators,routing,openapi}.py)
       * Strict request schemas (unknown fields and NUL characters refused), CSRF, auth,
         step-up MFA, idempotency, body size checked before reading
       * No SQL, no business rules
  -> Service layer (apps/<feature>/services/*.py)
       * Transactions, RLS context, orchestration, audit, outbox, idempotency
  -> Domain layer (apps/<feature>/domain/*.py)
       * Pure policy evaluators, role clearance, typed errors
  -> Models (apps/<feature>/models.py)
       * Models, constraints, indexes, migrations (RLS policies and WORM triggers)
  -> Platform (apps/platform/)
       * AuditEvent (WORM, sequenced hash chain), IdempotencyRecord, OutboxMessage,
         RateLimitBucket, RestoreTombstone, health probes, JSON log formatter
```

### Middleware Order (14 items)

Header middleware runs before the session checks, so early refusals still carry the security headers.

1. Request id
2. Security (HTTPS, HSTS)
3. `SecurityHeadersMiddleware`
4. Frame options
5. `ContentSecurityPolicyMiddleware`
6. Static files
7. Sessions
8. Common
9. CSRF
10. Authentication
11. Sign-in library account middleware
12. `SessionSecurityMiddleware` (session record, idle/absolute limits, revocation, MFA enrolment gate)
13. `ApiExceptionMiddleware` (JSON errors, 503 with `Retry-After` when the database is unavailable)
14. `RlsRequestScopeMiddleware`

`tests/test_production_settings.py` pins this order.

---

## 4. Implementation Checklist

### Phase 0 — Hygiene & UI Security

UI items are in PR #3 (closed, not merged), so they stay open here.

- [x] Fix `scripts/test_check_contracts.py` direct `shutil` import and format Python files (`ruff format`).
- [x] Extend `.semgrep/benems.yml` with manifest RSC ban, Python `SafeString`, and TS/JS DOM HTML sinks.
- [x] Update `.gitignore` for `*.sqlite3`, `db.sqlite3`, `playwright-report/`, `test-results/`.
- [ ] Unify `Suppression = 'Suppressed'` in `publicProjection.ts` and `PublicProjection.tsx`.
- [ ] Neutralize spreadsheet formula prefixes in `download.ts:toWordHtml()`.
- [ ] Require `export.request`, step-up MFA, and school-scope filtering in `reports.ts` and `Reports.tsx`.
- [ ] Harden `permissions.ts` (`portal.*` self-service actions, `grantExpiresAt` checks, remove implicit `System Admin` safeguarding bypass).
- [ ] Wire `AuthorizationContext` across all stores/pages and fix `GlobalSearchModal.tsx:81` school scope.
- [ ] Guard unguarded mutations, purges, and resets; block `portal.preview` mutations on self-service records.
- [ ] Harden `apiClient.ts` (`412 -> ConflictError`, reject empty `baseUrl`, caller `idempotencyKey`, `api` vs `json-server` mode).
- [ ] Guard `mockStore.ts` sync methods and `resetMockData()` in API mode; remove hardcoded `fallbackBeneficiary` in `beneficiaryProfileStore.ts`.
- [ ] Harden `session.ts` (`authenticated`, `grantExpiresAt`, `signOutSession()`, dev/test-only `setViewAs()`) and wire `Header.tsx`.
- [ ] Add `authApi.ts`, `StepUpMfaModal.tsx`, upgrade `AuthPages.tsx`, `AccessDenied.tsx`, and `RequireRole.tsx`.
- [ ] Add Vitest coverage for all Phase 0 security invariants.

### Phase 1 — Server Foundation

- [x] Update `api/pyproject.toml` (encryption and schema validation dependencies, `mypy` `apps` path, pytest markers) and `verify.ps1` (throwaway Fernet keys).
- [x] Harden `api/config/settings/{env,base,production,local,test}.py`: validated secret and Fernet keys, database timeouts, browser-only sign-in, database cache, `SESSION_COOKIE_AGE = 86400`, `CSRF_FAILURE_VIEW`, `TRUSTED_PROXY_COUNT`, runtime-derived dev/test keys that production refuses, and local settings that refuse a remote database.
- [x] Build `api/apps/platform/`: domain errors, models, RLS/audit/idempotency/outbox/ratelimit services, sealed-value helpers, middleware, error handlers, health probes, migrations with RLS helpers, WORM and TRUNCATE triggers, `platform_cache`, audit sequence and chain verifier, unique system idempotency keys.
- [x] Build `api/apps/identity/`: `AppUser`, `UserSession`, `Invitation`, `RoleGrant`, `MfaRecoveryRequest`; `BenemsMFAAdapter` and `BenemsAccountAdapter` in `accounts.py`; sign-in and MFA signals; policy evaluator with clearance, scope and separation of duties; services; strict schemas; views; management commands `kh_bootstrap_admin` (with `--safeguarding`), `kh_replay_restore_controls`, `kh_reseal_secrets`, `export_openapi`; migrations with identity RLS.
- [x] Wire `api/config/urls.py` with `/health/`, `/health/live`, `/health/ready`, the allow-listed `/api/v1/auth/` routes, `/api/v1/` (identity), and a JSON 404 for every other `/api` path.
- [x] Generate `api/openapi/benems.openapi.json` via `export_openapi` and validate with `scripts/check_contracts.py`.
- [x] Add adversarial tests (`test_mfa_and_accounts.py`, `test_policy_evaluator.py`, `test_schemas_and_openapi.py`, `test_identity_api.py`, and `test_database_security.py` marked `production_database`) and update existing settings/health tests.

### Phase 1 — Open Items

- Restore tombstones live in the same database as the backups they protect; they need a separate store.
- No outbox worker, purge or backlog metric yet, so invitation and password-reset emails are queued but not sent.
- Invitation tokens and MFA secrets share one encryption key; a separate outbox key is planned.
- Deployment: `TRUSTED_PROXY_COUNT` must match the real proxy chain, the load balancer health check must pass the allowed-hosts check, and the production cache stores values with pickle.
- The platform middleware imports identity services (a layering exception).

---

## 5. Verification Commands

```powershell
# Backend & contracts
.\verify.ps1 -Only ruff,mypy,django,pytest,contracts,gitleaks
.\verify.ps1 -Only semgrep -LocalSemgrep

# Tests that need the production database engine
$env:DATABASE_URL = 'postgresql://postgres@localhost:5432/postgres'; uv run --project api pytest --create-db

# UI (direct bins if pnpm is unavailable locally)
cd ui
.\node_modules\.bin\tsc.cmd -b
.\node_modules\.bin\eslint.cmd .
.\node_modules\.bin\vitest.cmd run
.\node_modules\.bin\vite.cmd build
```

---

## 6. Phase 2–4 Prerequisites (Deferred Until After Phase 1)

- **Phase 2:** Beneficiaries, scholars, families, education, scholarships state machine, missions/retreats with advisory locks, events/budgets, team/tasks — each using the Phase 1 layered template and RLS policies.
- **Phase 3:** Private encrypted S3 storage with malware scanning, signed short-lived downloads, full API parity replacing remaining `localStorage` stores, server-enforced k-anonymity projections and audited exports.
- **Phase 4:** CI job on the production database engine running the `production_database` tests (RLS cross-tenant/role isolation, WORM trigger denial, concurrent idempotency & race tests, restore-tombstone replay), Playwright E2E, `oasdiff` breaking-change gate, and AWS hardening.
