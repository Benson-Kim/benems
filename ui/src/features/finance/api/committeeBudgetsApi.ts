import { apiBaseUrl } from '@/lib/apiMode'
import { createTransport, segment, withQuery } from '@/lib/records/transport'
import type { CursorPage } from '@/lib/records/types'
import type { CommitteeBudgetsApi } from './budgetTypes'

const PAGE_SIZE = 25

export function createCommitteeBudgetsApi(baseUrl: string): CommitteeBudgetsApi {
  const { read, create, change } = createTransport(baseUrl)
  const budget = (id: string) => `/finance/budgets/${segment(id)}`
  const line = (id: string) => `/finance/governance-lines/${segment(id)}`
  const page = <T>(path: string, cursor: string | null, signal?: AbortSignal, more: Record<string, string | null> = {}) =>
    read<CursorPage<T>>(withQuery(path, { ...more, limit: PAGE_SIZE, cursor }), signal)
  const choices = async <T>(path: string, signal?: AbortSignal) => (await read<{ items: T[] }>(path, signal)).items

  return {
    listBudgets: (workspaceId, cursor, signal) => page('/finance/budgets', cursor, signal, { workspace_id: workspaceId }),
    getBudget: (id, signal) => read(budget(id), signal),
    createBudget: (input, options) => create('/finance/budgets', input, options),
    updateBudget: (id, input, options) => change('PUT', budget(id), input, options),
    replaceLines: (id, lines, options) => change('PUT', `${budget(id)}/lines`, { lines }, options),
    takeStep: (id, step, options) => change('POST', `${budget(id)}/${step}`, undefined, options),
    ratify: (id, motionId, options) => change('POST', `${budget(id)}/ratify`, { motion_id: motionId }, options),
    listSubjects: (workspaceId, level, search, signal) => choices(withQuery('/finance/budget-subjects', { workspace_id: workspaceId, level, search: search.trim() }), signal),
    listUsablePools: (id, signal) => choices(`${budget(id)}/usable-pools`, signal),
    listUnusedMotions: (workspaceId, signal) => choices(withQuery('/finance/unused-motions', { workspace_id: workspaceId }), signal),
    listEventCeilings: (eventId, signal) => choices(`/finance/events/${segment(eventId)}/ceilings`, signal),
    listEncumbrances: (lineId, cursor, signal) => page(`${line(lineId)}/encumbrances`, cursor, signal),
    encumber: (lineId, input, options) => create(`${line(lineId)}/encumbrances`, input, options),
    release: (id, input, options) => change('POST', `/finance/encumbrances/${segment(id)}/release`, input, options),
    listOverrides: (lineId, cursor, signal) => page(`${line(lineId)}/variance-overrides`, cursor, signal),
    requestOverride: (lineId, input, options) => create(`${line(lineId)}/variance-overrides`, input, options),
    approveOverride: (id, motionId, options) => change('POST', `/finance/variance-overrides/${segment(id)}/approve`, { motion_id: motionId }, options),
    listVirements: (budgetId, cursor, signal) => page('/finance/virements', cursor, signal, { budget_id: budgetId }),
    proposeVirement: (input, options) => create('/finance/virements', input, options),
    approveVirement: (id, motionId, options) => change('POST', `/finance/virements/${segment(id)}/approve`, { motion_id: motionId }, options),
  }
}

export const committeeBudgetsApi = createCommitteeBudgetsApi(apiBaseUrl)
