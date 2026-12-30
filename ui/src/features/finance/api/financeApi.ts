import { apiBaseUrl, isServerApiMode } from '@/lib/apiMode'
import { isAccountId as isServerId } from '@/lib/authHttp'
import { beneficiaryCode } from '@/lib/beneficiaryList'
import { searchServerBeneficiaries } from '@/features/beneficiaries/serverBeneficiaries'
import { loadSchools } from '@/features/schools/serverSchools'
import { demoFinanceApi } from './demoAdapter'
import { createReceiptFiles } from './receiptFiles'
import { createTransport, segment } from './transport'
import type { FinanceApi } from './types'

const PAGE_SIZE = 25

export function createFinanceApi(baseUrl: string): FinanceApi {
  const { page, everything, create, change } = createTransport(baseUrl)
  const event = (id: string) => `/finance/events/${segment(id)}`
  const line = (id: string) => `/finance/budget-lines/${segment(id)}`
  const record = (id: string) => `/finance/records/${segment(id)}`
  const allocation = (id: string) => `/finance/allocations/${segment(id)}`
  const pool = (id: string) => `/finance/pools/${segment(id)}`
  const refund = (id: string) => `/finance/pool-refunds/${segment(id)}`
  const withdrawal = (id: string) => `/finance/pool-withdrawals/${segment(id)}`

  return {
    keepsEvent: isServerId,

    listLines: (eventId, archived, signal) => everything(`${event(eventId)}/budget-lines`, { archived }, signal),
    createLine: (eventId, input, options) => create(`${event(eventId)}/budget-lines`, input, options),
    updateLine: (id, changes, options) => change('PATCH', line(id), changes, options),
    archiveLine: (id, reason, options) => change('POST', `${line(id)}/archive`, { reason }, options),
    restoreLine: (id, options) => change('POST', `${line(id)}/restore`, {}, options),
    deleteLine: (id, options) => change('DELETE', line(id), undefined, options),

    listRecords: (eventId, archived, signal) => everything(`${event(eventId)}/records`, { archived }, signal),
    createRecord: (eventId, input, options) => create(`${event(eventId)}/records`, input, options),
    updateRecord: (id, changes, options) => change('PATCH', record(id), changes, options),
    archiveRecord: (id, reason, options) => change('POST', `${record(id)}/archive`, { reason }, options),
    restoreRecord: (id, options) => change('POST', `${record(id)}/restore`, {}, options),

    ...createReceiptFiles(baseUrl),

    listAllocations: (eventId, archived, signal) => everything(`${event(eventId)}/allocations`, { archived }, signal),
    createAllocation: (eventId, input, options) => create(`${event(eventId)}/allocations`, input, options),
    updateAllocation: (id, changes, options) => change('PATCH', allocation(id), changes, options),
    approveAllocation: (id, options) => change('POST', `${allocation(id)}/approve`, {}, options),
    withdrawApproval: (id, reason, options) => change('POST', `${allocation(id)}/withdraw-approval`, { reason }, options),
    disburseAllocation: (id, input, options) => change('POST', `${allocation(id)}/disburse`, input, options),
    archiveAllocation: (id, reason, options) => change('POST', `${allocation(id)}/archive`, { reason }, options),
    restoreAllocation: (id, options) => change('POST', `${allocation(id)}/restore`, {}, options),
    deleteAllocation: (id, options) => change('DELETE', allocation(id), undefined, options),
    listStudentChoices: async (search, signal) => {
      const found = await searchServerBeneficiaries(search, 'College student', signal)
      return { choices: found.map((b) => ({ id: b.id, name: b.name, detail: `${beneficiaryCode(b)}, ${b.school}` })), isPartial: true }
    },
    listSchoolChoices: async (signal) => ({
      choices: (await loadSchools({ signal })).filter((s) => s.category !== 'College').map(({ id, name, code }) => ({ id, name, detail: code })),
      isPartial: false,
    }),

    listPools: (archived, cursor, signal) => page('/finance/pools', { archived, limit: PAGE_SIZE, cursor }, signal),
    createPool: (input, options) => create('/finance/pools', input, options),
    updatePool: (id, changes, options) => change('PATCH', pool(id), changes, options),
    archivePool: (id, reason, options) => change('POST', `${pool(id)}/archive`, { reason }, options),
    restorePool: (id, options) => change('POST', `${pool(id)}/restore`, {}, options),
    deposit: (id, input, options) => create(`${pool(id)}/deposits`, input, options),
    listRefunds: (id, cursor, signal) => page(`${pool(id)}/refunds`, { limit: PAGE_SIZE, cursor }, signal),
    recordRefund: (id, movementId, input, options) => create(`${pool(id)}/movements/${segment(movementId)}/refunds`, input, options),
    confirmRefund: (id, options) => change('POST', `${refund(id)}/confirm`, {}, options),
    rejectRefund: (id, reason, options) => change('POST', `${refund(id)}/reject`, { reason }, options),
    listMovements: (id, cursor, signal) => page(`${pool(id)}/movements`, { limit: PAGE_SIZE, cursor }, signal),
    listWithdrawals: (id, cursor, signal) => page(`${pool(id)}/withdrawals`, { limit: PAGE_SIZE, cursor }, signal),
    requestWithdrawal: (id, input, options) => create(`${pool(id)}/withdrawals`, input, options),
    approveWithdrawal: (id, note, options) => change('POST', `${withdrawal(id)}/approve`, { note }, options),
    rejectWithdrawal: (id, note, options) => change('POST', `${withdrawal(id)}/reject`, { note }, options),
    executeWithdrawal: (id, options) => change('POST', `${withdrawal(id)}/execute`, {}, options),
  }
}

export const financeApi: FinanceApi = isServerApiMode ? createFinanceApi(apiBaseUrl) : demoFinanceApi
