# Mock API (`json-server`)

This directory backs the BeneMS frontend while the `/api/v1` backend is being built.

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

The existing `createMockStore` collections, plus seven more:

- Core stores: `beneficiaries`, `budgetLines`, `financialRecords`, `events`, `messages`, `missionAllocations`, `surveyAssignments`, `tasks`, `teamMembers`, `transcripts`
- Additional collections: `familyMembers`, `familyNotes`, `familyDocuments`, `schools`, `schoolCommunications`, `users`, `auditEvents`

Scholarships are not served here. Outside the real API they run in the browser, because their rules span the whole case and a plain collection cannot enforce them. The demo keeps no record of who has review authority, so any current member can be chosen as a reviewer there; the server offers only people who have it.

## Migrating a store

Replace synchronous `createMockStore<T>(...)` calls with `createApiStore<T>('<collection>')` from `@/lib/apiClient` inside TanStack Query hooks. Every record carries `id`, `version`, and `archivedAt`, so optimistic concurrency (`ConflictError`) works the same way before swapping `VITE_API_BASE_URL` to the real `/api/v1`.
