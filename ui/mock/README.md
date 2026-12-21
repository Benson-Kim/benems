# Mock API (`json-server`)

This directory backs the BeneMS frontend while the Django `/api/v1` backend is being built.

## Quick start

```bash
cd ui
pnpm add -D json-server
pnpm mock:api
```

In a second terminal:

```bash
cd ui
cp .env.example .env.local
pnpm dev
```

`json-server` serves `mock/db.json` at `http://127.0.0.1:3001`.

## Collections

All 11 existing `createMockStore` collections plus ADR-033 additions:

- Core stores: `beneficiaries`, `budgetLines`, `financialRecords`, `events`, `messages`, `missionAllocations`, `scholarships`, `surveyAssignments`, `tasks`, `teamMembers`, `transcripts`
- Additional ADR-033 collections: `familyMembers`, `familyNotes`, `familyDocuments`, `schools`, `schoolCommunications`, `users`, `auditEvents`

## Migrating a store

Replace synchronous `createMockStore<T>(...)` calls with `createApiStore<T>('<collection>')` from `@/lib/apiClient` inside TanStack Query hooks. Every record carries `id`, `version`, and `archivedAt`, so optimistic concurrency (`ConflictError`) works the same way before swapping `VITE_API_BASE_URL` to Django `/api/v1`.
