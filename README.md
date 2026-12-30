# BeneMS

KenyaHELP beneficiary management. `api/` is the Django 5.2 LTS back end (Python 3.13) and `ui/` is the React 19 + Vite front end. Both are served from one origin: Django serves the built UI and the `/api/v1` JSON, with session cookies and CSRF.

## Set up

You need [uv](https://docs.astral.sh/uv/), Node (the version in `.nvmrc`), [pnpm](https://pnpm.io/) (the version in `ui/package.json`), git and [gitleaks](https://github.com/gitleaks/gitleaks) (`winget install Gitleaks.Gitleaks`).

```powershell
.\verify.ps1 -Install
```

`-Install` runs the locked installs (`uv sync --locked` in `api/`, `pnpm install --frozen-lockfile` in `ui/`) and fetches the browser the tests drive before the checks.

## Verify

One command runs every check. CI (`.github/workflows/verify.yml`) runs the same script, shared out over several machines.

```powershell
.\verify.ps1
.\verify.ps1 -Only ruff,pytest
.\verify.ps1 -Skip pnpm-audit
```

| Check | What it runs |
| --- | --- |
| ruff | `ruff check` and `ruff format --check` on `api/` and `scripts/` |
| mypy | strict type checks of the server |
| settings | `check --deploy --fail-level WARNING` on production settings, and `makemigrations --check` |
| pytest | `api/tests` (against PostgreSQL when `DATABASE_URL` is set); `-TestPart 2/5` runs one share of the files, which is how CI spreads them over five machines |
| tsc, eslint, vitest, build | `pnpm typecheck`, `pnpm lint`, `pnpm test`, `pnpm build` in `ui/` |
| browser | `pnpm test:browser` in `ui/`: the built app in real browsers against the real server, on a database of its own; skipped without `DATABASE_URL` |
| gitleaks | the working tree, and the full history of the checked-out branch |
| semgrep | the rules in `.semgrep/`, after testing them against their samples; `-RegistryRules` adds the public Python, server, TypeScript and React rule packs, which are fetched live and so stay out of CI |
| pip-audit | every locked Python package, hashes required |
| pnpm-audit | `ui/` dependencies, moderate and above |
| contracts | `scripts/check_contracts.py`: every OpenAPI contract validates, a pinned reference pack (when present) matches its `SHA256SUMS.txt`, and a changed contract has no breaking change against the base ref (needs [oasdiff](https://github.com/oasdiff/oasdiff) only when a contract changed) |

## Run the UI

```powershell
pnpm --dir ui dev
```

## Infrastructure

[infra/README.md](infra/README.md) covers the cloud accounts, database roles, runbooks and cost. The `infrastructure` workflow checks that code.
