import { apiBaseUrl } from '@/lib/apiMode'
import type { LedgerApi } from './ledgerTypes'
import { createTransport, segment } from './transport'

const PAGE_SIZE = 25

/** The general ledger is kept by the server only, so the demo has no version of it. */
export function createLedgerApi(baseUrl: string): LedgerApi {
  const { read, page, everything, create, change } = createTransport(baseUrl)
  const period = (id: string) => `/finance/fiscal-periods/${segment(id)}`
  const voucher = (id: string) => `/finance/journal-vouchers/${segment(id)}`
  const entry = (id: string) => `/finance/journal-batches/${segment(id)}`

  return {
    listAccounts: (signal) => everything('/finance/accounts', {}, signal),
    createAccount: (input, options) => create('/finance/accounts', input, options),
    updateAccount: (id, changes, options) => change('PATCH', `/finance/accounts/${segment(id)}`, changes, options),
    trialBalance: (asOf, signal) => read(`/finance/trial-balance?as_of=${encodeURIComponent(asOf)}`, signal),

    listYears: (signal) => everything('/finance/fiscal-years', {}, signal),
    createYear: (input, options) => create('/finance/fiscal-years', input, options),
    movePeriod: (id, move, options) => change('POST', `${period(id)}/${move}`, {}, options),
    askToReopen: (id, input, options) => create(`${period(id)}/reopen-requests`, input, options),
    approveReopening: (id, options) => change('POST', `/finance/period-reopens/${segment(id)}/approve`, {}, options),

    listVouchers: (cursor, signal) => page('/finance/journal-vouchers', { limit: PAGE_SIZE, cursor }, signal),
    createVoucher: (input, options) => create('/finance/journal-vouchers', input, options),
    updateVoucher: (id, input, options) => change('PATCH', voucher(id), input, options),
    submitVoucher: (id, options) => change('POST', `${voucher(id)}/submit`, {}, options),
    approveVoucher: (id, seen, options) => change('POST', `${voucher(id)}/approve`, seen ?? {}, options),
    cancelVoucher: (id, reason, options) => change('POST', `${voucher(id)}/cancel`, { reason }, options),

    listEntries: (cursor, signal) => page('/finance/journal-batches', { limit: PAGE_SIZE, cursor }, signal),
    getEntry: (id, signal) => read(entry(id), signal),
    askToReverse: (id, reason, options) => create(`${entry(id)}/reverse`, { reason }, options),
  }
}

export const ledgerApi: LedgerApi = createLedgerApi(apiBaseUrl)
