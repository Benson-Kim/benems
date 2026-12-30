import { apiBaseUrl } from '@/lib/apiMode'
import type { FxApi, FxQuote } from './fxTypes'
import { createTransport, segment } from './transport'

const PAGE_SIZE = 25

/** Rates, wires and lots are kept by the server only, so the demo has no version of them. */
export function createFxApi(baseUrl: string): FxApi {
  const { page, create, change } = createTransport(baseUrl)
  const quote = (id: string) => `/finance/fx-quotes/${segment(id)}`
  const transfer = (id: string) => `/finance/fx-transfers/${segment(id)}`

  return {
    listQuotes: (cursor, signal) => page('/finance/fx-quotes', { limit: PAGE_SIZE, cursor }, signal),
    latestQuote: async (base, against, signal) => {
      const found = await page<FxQuote>('/finance/fx-quotes', { base_currency: base, quote_currency: against, in_use: true, limit: 1 }, signal)
      return found.items[0] ?? null
    },
    recordQuote: (input, options) => create('/finance/fx-quotes', input, options),
    approveQuote: (id, options) => change('POST', `${quote(id)}/approve`, {}, options),
    rejectQuote: (id, reason, options) => change('POST', `${quote(id)}/reject`, { reason }, options),

    listTransfers: (cursor, signal) => page('/finance/fx-transfers', { limit: PAGE_SIZE, cursor }, signal),
    startTransfer: (input, options) => create('/finance/fx-transfers', input, options),
    moveTransfer: (id, move, options) => change('POST', `${transfer(id)}/${move}`, {}, options),
    cancelTransfer: (id, reason, options) => change('POST', `${transfer(id)}/cancel`, { reason }, options),

    listLots: (poolId, cursor, signal) => page(`/finance/pools/${segment(poolId)}/fx-lots`, { limit: PAGE_SIZE, cursor }, signal),
  }
}

export const fxApi: FxApi = createFxApi(apiBaseUrl)
