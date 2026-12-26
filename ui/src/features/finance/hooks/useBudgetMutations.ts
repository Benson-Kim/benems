import { useMemo } from 'react'
import { financeApi } from '../api/financeApi'
import type { BudgetLineInput, FinancialRecordChanges, FinancialRecordInput, Ref } from '../api/types'
import { LINE_WORDS, RECORD_WORDS } from '../model/errors'
import { useFinanceKeys } from './useFinanceKeys'
import { useFinanceWrite } from './useFinanceWrite'

const useEventKey = (eventId: string) => {
  const keys = useFinanceKeys()
  return useMemo(() => keys.event(eventId), [keys, eventId])
}

export function useLineMutations(eventId: string) {
  const { form, change } = useFinanceWrite('change this budget', LINE_WORDS, useEventKey(eventId))
  return {
    form,
    create: (input: BudgetLineInput, onSaved?: () => void) =>
      change({ intent: ['create', input], send: (key) => financeApi.createLine(eventId, input, { key }), onSaved }),
    update: ({ id, version }: Ref, changes: Partial<BudgetLineInput>, onSaved?: () => void) =>
      change({ intent: [id, version, 'update', changes], send: (key) => financeApi.updateLine(id, changes, { key, version }), stepUp: true, onSaved }),
    archive: ({ id, version }: Ref, reason: string, onSaved?: () => void) =>
      change({ intent: [id, version, 'archive', reason], send: (key) => financeApi.archiveLine(id, reason, { key, version }), onSaved }),
    restore: ({ id, version }: Ref, onSaved?: () => void) =>
      change({ intent: [id, version, 'restore'], send: (key) => financeApi.restoreLine(id, { key, version }), onSaved }),
    remove: ({ id, version }: Ref, onSaved?: () => void) =>
      change({ intent: [id, version, 'delete'], send: (key) => financeApi.deleteLine(id, { key, version }), stepUp: true, onSaved }),
  }
}

export function useRecordMutations(eventId: string) {
  const { form, change } = useFinanceWrite('change this record', RECORD_WORDS, useEventKey(eventId))
  return {
    form,
    create: (input: FinancialRecordInput, onSaved?: () => void) =>
      change({ intent: ['create', input], send: (key) => financeApi.createRecord(eventId, input, { key }), onSaved }),
    update: ({ id, version }: Ref, changes: FinancialRecordChanges, onSaved?: () => void) =>
      change({ intent: [id, version, 'update', changes], send: (key) => financeApi.updateRecord(id, changes, { key, version }), onSaved }),
    archive: ({ id, version }: Ref, reason: string, onSaved?: () => void) =>
      change({ intent: [id, version, 'archive', reason], send: (key) => financeApi.archiveRecord(id, reason, { key, version }), onSaved }),
    restore: ({ id, version }: Ref, onSaved?: () => void) =>
      change({ intent: [id, version, 'restore'], send: (key) => financeApi.restoreRecord(id, { key, version }), onSaved }),
  }
}
