import { useMemo } from 'react'
import { useInfiniteQuery, useQuery, useQueryClient, type QueryKey } from '@tanstack/react-query'
import { useSettled } from '@/components/records/useLinkFilters'
import { useWrite } from '@/components/records/useWrite'
import { wordsFor, type FailureWords } from '@/lib/records/failures'
import { paged, rowsOf } from '@/lib/records/paging'
import type { ChangeOptions, CursorPage } from '@/lib/records/types'
import { scopedQueryKey } from '@/lib/scopedQueryKey'
import { useSignedInUser } from '@/lib/session'
import { committeeBudgetsApi } from '../api/committeeBudgetsApi'
import type {
  AmountAndReason,
  BudgetStep,
  BudgetTermsInput,
  CommitteeBudget,
  CommitteeBudgetInput,
  Encumbrance,
  EncumbranceInput,
  PlannedLineInput,
  VarianceOverride,
  Virement,
  VirementInput,
} from '../api/budgetTypes'
import type { Ref } from '../api/types'
import type { HierarchyLevel } from '../model/budgetGovernance'

/** A seat on one committee opens its budgets, so the seat somebody is using is part of every key. */
function useBudgetKeys() {
  const user = useSignedInUser()
  return useMemo(() => {
    const under = (...parts: unknown[]) => scopedQueryKey(user, 'committee-budgets', ...parts)
    return {
      all: under(),
      list: (workspaceId: string | null) => under('list', workspaceId),
      one: (id: string) => under('one', id),
      pools: (id: string) => under('pools', id),
      motions: (workspaceId: string) => under('motions', workspaceId),
      subjects: (workspaceId: string, level: string, search: string) => under('subjects', workspaceId, level, search),
      ceilings: (eventId: string) => under('ceilings', eventId),
      encumbrances: (lineId: string) => under('encumbrances', lineId),
      overrides: (lineId: string) => under('overrides', lineId),
      virements: (budgetId: string) => under('virements', budgetId),
    }
  }, [user])
}

function usePagedList<T>(queryKey: QueryKey, load: (cursor: string | null, signal: AbortSignal) => Promise<CursorPage<T>>) {
  const list = useInfiniteQuery({ queryKey, ...paged(load) })
  return { list, rows: useMemo(() => rowsOf(list.data), [list.data]) }
}

/** Without a committee: every budget this person may open, those of other committees included. */
export const useCommitteeBudgets = (workspaceId: string | null) =>
  usePagedList(useBudgetKeys().list(workspaceId), (cursor, signal) => committeeBudgetsApi.listBudgets(workspaceId, cursor, signal))

export const useCommitteeBudget = (id: string) =>
  useQuery({ queryKey: useBudgetKeys().one(id), queryFn: ({ signal }) => committeeBudgetsApi.getBudget(id, signal), enabled: Boolean(id) })

export const useUsablePools = (budgetId: string) =>
  useQuery({ queryKey: useBudgetKeys().pools(budgetId), queryFn: ({ signal }) => committeeBudgetsApi.listUsablePools(budgetId, signal) })

export const useUnusedMotions = (workspaceId: string) =>
  useQuery({ queryKey: useBudgetKeys().motions(workspaceId), queryFn: ({ signal }) => committeeBudgetsApi.listUnusedMotions(workspaceId, signal) })

export function useBudgetSubjects(workspaceId: string, level: HierarchyLevel, text: string, enabled: boolean) {
  const search = useSettled(text)
  return useQuery({
    queryKey: useBudgetKeys().subjects(workspaceId, level, search),
    queryFn: ({ signal }) => committeeBudgetsApi.listSubjects(workspaceId, level, search, signal),
    enabled,
  })
}

export const useEventCeilings = (eventId: string, enabled: boolean) =>
  useQuery({ queryKey: useBudgetKeys().ceilings(eventId), queryFn: ({ signal }) => committeeBudgetsApi.listEventCeilings(eventId, signal), enabled })

export const useEncumbrances = (lineId: string) =>
  usePagedList(useBudgetKeys().encumbrances(lineId), (cursor, signal) => committeeBudgetsApi.listEncumbrances(lineId, cursor, signal))

export const useOverrides = (lineId: string) =>
  usePagedList(useBudgetKeys().overrides(lineId), (cursor, signal) => committeeBudgetsApi.listOverrides(lineId, cursor, signal))

export const useVirements = (budgetId: string) =>
  usePagedList(useBudgetKeys().virements(budgetId), (cursor, signal) => committeeBudgetsApi.listVirements(budgetId, cursor, signal))

const BUDGET = wordsFor('budget')
const ENCUMBRANCE = wordsFor('reservation')
const OVERRIDE = wordsFor('request')
const VIREMENT = wordsFor('move')

interface Step<T> {
  intent: readonly unknown[]
  fallback: string
  words: FailureWords
  stepUp?: boolean
  onSaved?: (saved: T) => void
}

/** Every change moves figures that other lists show too, so all of them are read again before it counts as saved. */
function useBudgetWrite(purpose: string) {
  const client = useQueryClient()
  const { all } = useBudgetKeys()
  const { save, ...form } = useWrite(purpose)
  const refresh = () => client.invalidateQueries({ queryKey: all })
  const add = <T>({ onSaved, ...step }: Step<T>, send: (key: string) => Promise<T>) =>
    save<T>({ ...step, send, settle: refresh, onStale: () => void refresh() }, onSaved)
  const change = <T>({ id, version }: Ref, step: Step<T>, send: (options: ChangeOptions) => Promise<T>) =>
    add({ ...step, intent: [id, version, ...step.intent] }, (key) => send({ key, version }))
  return { form, add, change }
}

type Saved<T> = (saved: T) => void

export function useBudgetMutations() {
  const { form, add, change } = useBudgetWrite('Change a committee budget')
  return {
    form,
    create: (input: CommitteeBudgetInput, onSaved: Saved<CommitteeBudget>) =>
      add({ intent: ['create', input], fallback: 'The budget could not be saved. Try again.', words: BUDGET, onSaved }, (key) => committeeBudgetsApi.createBudget(input, { key })),
    update: (row: Ref, input: BudgetTermsInput, onSaved: Saved<CommitteeBudget>) =>
      change(row, { intent: ['update', input], fallback: 'The budget could not be saved. Try again.', words: BUDGET, onSaved }, (options) => committeeBudgetsApi.updateBudget(row.id, input, options)),
    replaceLines: (row: Ref, lines: readonly PlannedLineInput[], onSaved: Saved<CommitteeBudget>) =>
      change(row, { intent: ['lines', lines], fallback: 'The lines could not be saved. Try again.', words: BUDGET, onSaved }, (options) => committeeBudgetsApi.replaceLines(row.id, lines, options)),
    takeStep: (row: Ref, step: BudgetStep, onSaved: Saved<CommitteeBudget>) =>
      change(row, { intent: [step], fallback: 'This could not be saved. Try again.', words: BUDGET, stepUp: true, onSaved }, (options) => committeeBudgetsApi.takeStep(row.id, step, options)),
    ratify: (row: Ref, motionId: string, onSaved: Saved<CommitteeBudget>) =>
      change(row, { intent: ['ratify', motionId], fallback: 'The budget could not be ratified. Try again.', words: BUDGET, stepUp: true, onSaved }, (options) => committeeBudgetsApi.ratify(row.id, motionId, options)),
  }
}

export function useEncumbranceMutations() {
  const { form, add, change } = useBudgetWrite('Commit a committee’s money')
  return {
    form,
    encumber: (lineId: string, input: EncumbranceInput, onSaved: Saved<Encumbrance>) =>
      add({ intent: [lineId, input], fallback: 'The money could not be reserved. Try again.', words: ENCUMBRANCE, stepUp: true, onSaved }, (key) => committeeBudgetsApi.encumber(lineId, input, { key })),
    release: (row: Ref, input: AmountAndReason, onSaved: Saved<Encumbrance>) =>
      change(row, { intent: ['release', input], fallback: 'The money could not be given back. Try again.', words: ENCUMBRANCE, stepUp: true, onSaved }, (options) => committeeBudgetsApi.release(row.id, input, options)),
  }
}

export function useCeilingMutations() {
  const { form, add, change } = useBudgetWrite('Change a budget ceiling')
  return {
    form,
    requestOverride: (lineId: string, input: AmountAndReason, onSaved: Saved<VarianceOverride>) =>
      add({ intent: ['override', lineId, input], fallback: 'The request could not be sent. Try again.', words: OVERRIDE, stepUp: true, onSaved }, (key) => committeeBudgetsApi.requestOverride(lineId, input, { key })),
    approveOverride: (row: Ref, motionId: string | null, onSaved: Saved<VarianceOverride>) =>
      change(row, { intent: ['allow', motionId], fallback: 'The request could not be allowed. Try again.', words: OVERRIDE, stepUp: true, onSaved }, (options) => committeeBudgetsApi.approveOverride(row.id, motionId, options)),
    propose: (input: VirementInput, onSaved: Saved<Virement>) =>
      add({ intent: ['move', input], fallback: 'The move could not be proposed. Try again.', words: VIREMENT, stepUp: true, onSaved }, (key) => committeeBudgetsApi.proposeVirement(input, { key })),
    approveVirement: (row: Ref, motionId: string | null, onSaved: Saved<Virement>) =>
      change(row, { intent: ['agree', motionId], fallback: 'The move could not be approved. Try again.', words: VIREMENT, stepUp: true, onSaved }, (options) => committeeBudgetsApi.approveVirement(row.id, motionId, options)),
  }
}
