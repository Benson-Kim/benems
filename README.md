# BeneMS

KenyaHELP beneficiary management. `api/` is the Django 5.2 LTS back end (Python 3.13) and `ui/` is the React 19 + Vite front end. Both are served from one origin: Django serves the built UI and the `/api/v1` JSON, with session cookies and CSRF.

## Set up

You need [uv](https://docs.astral.sh/uv/), Node (the version in `.nvmrc`), git and [gitleaks](https://github.com/gitleaks/gitleaks) (`winget install Gitleaks.Gitleaks`).

```powershell
.\verify.ps1 -Install
```

`-Install` runs the locked installs (`uv sync --locked` in `api/`, `npm ci` in `ui/`) before the checks.

## Verify

One command runs every check. CI (`.github/workflows/verify.yml`) runs the same script.

```powershell
.\verify.ps1
.\verify.ps1 -Only ruff,pytest
.\verify.ps1 -Skip npm-audit
```

| Check | What it runs |
| --- | --- |
| ruff | `ruff check` and `ruff format --check` on `api/` and `scripts/` |
| mypy | strict mypy with django-stubs |
| django | `check --deploy --fail-level WARNING` on production settings, and `makemigrations --check` |
| pytest | `api/tests` (against PostgreSQL when `DATABASE_URL` is set) |
| tsc, eslint, vitest | `npm run typecheck`, `npm run lint`, `npm test` in `ui/` |
| gitleaks | the working tree, and the git history once there is a commit |
| semgrep | the Python, Django, TypeScript and React rule packs, plus `.semgrep/` |
| pip-audit | every locked Python package, hashes required |
| npm-audit | `ui/` dependencies, moderate and above |
| contracts | `scripts/check_contracts.py`: every OpenAPI contract validates, a pinned reference pack (when present) matches its `SHA256SUMS.txt`, and a changed contract has no breaking change against the base ref (needs [oasdiff](https://github.com/oasdiff/oasdiff) only when a contract changed) |

## Run the UI

```powershell
npm run dev --prefix ui
```
