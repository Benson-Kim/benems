# BeneMS Phase 0 & Phase 1 Remediation Plan

Stack: **Python 3.13 · Django 5.2.20 LTS · `django-allauth[mfa]>=65.23.0` · PostgreSQL 17 · React 19 · Vite 8 · TypeScript 6** (single origin per `docs/adr/BMS-001-react-front-end-on-one-origin.md`).

> **Scope:** Complete and verify Phase 0 (CI/hygiene, UI security, `AuthorizationContext` wiring, ADR-033 governance UI) and Phase 1 (Django layered foundation, fail-closed settings, `allauth` headless browser-only MFA, PostgreSQL 17 RLS + WORM audit, health probes, OpenAPI 3.1 contract) before beginning Phase 2+ domain apps. `docs/SECURITY_AND_BACKEND_PLAN.md` remains intact.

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

## 2. Confirmed Phase 1 Backend & `django-allauth 65.23.3` Traps

1. **`DefaultMFAAdapter.encrypt()` / `decrypt()` are plaintext no-ops** — must override via `BenemsMFAAdapter` using `MultiFernet` keyed by `settings.MFA_ENCRYPTION_KEYS`.
2. **Default `HEADLESS_CLIENTS` includes `"app"`**, mounting `@csrf_exempt` `/app/v1/...` routes — restrict to `HEADLESS_CLIENTS = ("browser",)` and `SessionTokenStrategy`.
3. **TOTP replay prevention and rate limits use `CACHES["default"]`** — configure PostgreSQL `DatabaseCache` (`platform_cache`) in `production.py` so multi-worker Gunicorn shares state.
4. **`get_client_ip_from_xff()` raises `ImproperlyConfigured` (500)** when `len(ips) < TRUSTED_PROXY_COUNT` — wrap safely in `apps.platform.services.ratelimit.extract_client_ip`.
5. **Headless URL nesting** — mount `build_urlpatterns(Client.BROWSER)` under `/api/v1/auth/`.
6. **Missing `AccountMiddleware`** — register `allauth.account.middleware.AccountMiddleware`.
7. **`DEFAULT_FROM_EMAIL`** — bind to `SES_FROM_ADDRESS` in `production.py`.
8. **Health probe HTTPS exemptions** — exempt `/health/`, `/health/live`, `/health/ready` in `SECURE_REDIRECT_EXEMPT`.
9. **Weak env/key validation** — `env.py` accepts `"verify"` for secrets and `verify.ps1` `New-ThrowawayKey` emits 48-byte standard Base64 instead of a valid 32-byte URL-safe Base64 Fernet key.
10. **Session lifetime** — set `SESSION_COOKIE_AGE = 86400` in `base.py` and enforce tiered idle/absolute limits (`1200s/28800s` privileged, `3600s/86400s` standard) in `UserSession` + `SessionSecurityMiddleware`.
11. **PostgreSQL 17 RLS with `CONN_MAX_AGE = 60`** — use only transaction-local `set_config(..., true)` inside `transaction.atomic()`, wrap `current_setting(..., true)` in `NULLIF(..., '')::uuid`, keep `ATOMIC_REQUESTS = False`, and assert no dangling atomic block in `request_finished`.

---

## 3. Target Layered Backend Architecture

```text
HTTP Request
  -> Middleware (RequestId -> Security -> WhiteNoise -> Session -> Common -> CSRF -> Auth -> Account -> SessionSecurity -> XFrameOptions -> CSP -> ActorRLSContext)
  -> API / Controller Layer (apps/<feature>/api/{views,schemas,decorators,urls,openapi}.py)
       * Validates strict Pydantic v2 DTOs (extra="forbid"), CSRF, auth, step-up MFA, idempotency
       * No SQL, no heavy business rules
  -> Service / Command Layer (apps/<feature>/services/*.py)
       * Transactions, RLS context, orchestration, audit emission, outbox enqueue, idempotency
  -> Domain / Policy Layer (apps/<feature>/domain/*.py)
       * Pure Python policy evaluators, state machines, typed errors
  -> Repository / Models Layer (apps/<feature>/models.py)
       * Django ORM models, constraints, indexes, migrations (RLS + WORM triggers)
  -> Platform / Infrastructure (apps/platform/)
       * AuditEvent (WORM), IdempotencyRecord, OutboxMessage, RateLimitBucket, RestoreTombstone, health probes
```

### Middleware Order (14 items)

1. `apps.platform.http.middleware.RequestIdMiddleware`
2. `django.middleware.security.SecurityMiddleware`
3. `whitenoise.middleware.WhiteNoiseMiddleware`
4. `django.contrib.sessions.middleware.SessionMiddleware`
5. `django.middleware.common.CommonMiddleware`
6. `django.middleware.csrf.CsrfViewMiddleware`
7. `django.contrib.auth.middleware.AuthenticationMiddleware`
8. `allauth.account.middleware.AccountMiddleware`
9. `apps.platform.http.middleware.SessionSecurityMiddleware`
10. `django.middleware.clickjacking.XFrameOptionsMiddleware`
11. `config.middleware.ContentSecurityPolicyMiddleware`
12. `apps.platform.http.middleware.ApiExceptionMiddleware`
13. `apps.platform.http.middleware.SecurityHeadersMiddleware`
14. `apps.platform.http.middleware.RlsRequestScopeMiddleware`

*(Verify exact compatibility with `django-allauth` and Django deploy checks during Step 5.)*

---

## 4. Implementation Checklist

### Phase 0 — Hygiene & UI Security

- [ ] Fix `scripts/test_check_contracts.py` direct `shutil` import and format Python files (`ruff format`).
- [ ] Extend `.semgrep/benems.yml` with manifest RSC ban, Python `SafeString`, and TS/JS DOM HTML sinks.
- [ ] Update `.gitignore` for `*.sqlite3`, `db.sqlite3`, `playwright-report/`, `test-results/`.
- [ ] Unify `Suppression = 'Suppressed'` in `publicProjection.ts` and `PublicProjection.tsx`.
- [ ] Neutralize spreadsheet formula prefixes in `download.ts:toWordHtml()`.
- [ ] Require `export.request`, step-up MFA, and school-scope filtering in `reports.ts` and `Reports.tsx`.
- [ ] Harden `permissions.ts` (`portal.*` self-service actions, `grantExpiresAt` checks, remove implicit `System Admin` safeguarding bypass).
- [ ] Wire `AuthorizationContext` across all stores/pages and fix `GlobalSearchModal.tsx:81` school scope.
- [ ] Guard unguarded mutations, purges, and resets; block `portal.preview` mutations on self-service records.
- [ ] Harden `apiClient.ts` (`412 -> ConflictError`, reject empty `baseUrl`, caller `idempotencyKey`, `django` vs `json-server` mode).
- [ ] Guard `mockStore.ts` sync methods and `resetMockData()` in API mode; remove hardcoded `fallbackBeneficiary` in `beneficiaryProfileStore.ts`.
- [ ] Harden `session.ts` (`authenticated`, `grantExpiresAt`, `signOutSession()`, dev/test-only `setViewAs()`) and wire `Header.tsx`.
- [ ] Add `authApi.ts`, `StepUpMfaModal.tsx`, upgrade `AuthPages.tsx`, `AccessDenied.tsx`, and `RequireRole.tsx`.
- [ ] Add Vitest coverage for all Phase 0 security invariants.

### Phase 1 — Django 5.2 Backend Foundation

- [ ] Update `api/pyproject.toml` (`cryptography`, `pydantic`, `mypy` `apps` path, pytest markers) and `verify.ps1` (`New-ThrowawayFernetKey`).
- [ ] Harden `api/config/settings/{env,base,production,local,test}.py` with validated secret/Fernet keys, PG timeouts, `allauth` browser-only headless config, `DatabaseCache`, `SESSION_COOKIE_AGE = 86400`, `CSRF_FAILURE_VIEW`, `TRUSTED_PROXY_COUNT`, and runtime-derived dev/test keys.
- [ ] Build `api/apps/platform/` (domain errors, models, RLS/audit/idempotency/outbox/ratelimit services, middleware, error handlers, `/health/live` & `/health/ready`, migrations with RLS helpers, WORM triggers, `platform_cache`).
- [ ] Build `api/apps/identity/` (`AppUser`, `UserSession`, `Invitation`, `RoleGrant`, `MfaRecoveryRequest`, `BenemsMFAAdapter`, `BenemsAccountAdapter`, policy evaluator, services, strict Pydantic schemas, views, URLs, management commands `kh_bootstrap_admin`, `kh_replay_restore_controls`, `export_openapi`, migrations with identity RLS).
- [ ] Wire `api/config/urls.py` with `/health/`, `/health/live`, `/health/ready`, `/api/v1/auth/` (browser client only), `/api/v1/` (identity), and JSON 404 catch-all.
- [ ] Generate `api/openapi/benems.openapi.json` via `export_openapi` and validate with `scripts/check_contracts.py`.
- [ ] Add adversarial tests (`test_mfa_and_adapters.py`, `test_policy_evaluator.py`, `test_schemas_and_openapi.py`, `@pytest.mark.postgres` `test_postgres_security.py`) and update existing settings/health tests.

---

## 5. Verification Commands

```powershell
# Backend & contracts
.\verify.ps1 -Only ruff,mypy,django,pytest,contracts,gitleaks
.\verify.ps1 -Only semgrep -LocalSemgrep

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
- **Phase 3:** Private encrypted S3 storage (`django-storages`) with malware scanning, signed short-lived downloads, full API parity replacing remaining `localStorage` stores, server-enforced k-anonymity projections and audited exports.
- **Phase 4:** Live PostgreSQL 17 CI job running `@pytest.mark.postgres` (RLS cross-tenant/role isolation, WORM trigger denial, concurrent idempotency & race tests, restore-tombstone replay), Playwright E2E, `oasdiff` breaking-change gate, and AWS hardening.
