# BeneMS UI

React 19 + TypeScript + Vite + Tailwind CSS v4 + TanStack Query frontend for the KenyaHELP Beneficiary & Graduate Management System.

## Scripts

Run from `ui/`:

```bash
pnpm dev          # Start Vite dev server on http://127.0.0.1:5173
pnpm mock:api     # Start local json-server mock API on http://127.0.0.1:3001
pnpm typecheck    # Run strict TypeScript project references check (tsc -b)
pnpm lint         # Run ESLint across the UI workspace
pnpm test         # Run Vitest unit tests
pnpm build        # Typecheck and build the production bundle into dist/
pnpm preview      # Preview dist/ on 127.0.0.1
```

## Local API mode

By default the UI runs against local seeded mock stores in `localStorage`. To point it at the local `json-server` mock API (or a local Django `/api/v1` backend):

```bash
cp .env.example .env.local
pnpm mock:api
pnpm dev
```

See `mock/README.md` for collection schemas.
