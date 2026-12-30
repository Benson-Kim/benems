import type { Currency } from '@/lib/money'
import type { ChangeOptions, CursorPage, PersonRef, Ref, WriteOptions } from './types'

export interface FxQuote extends Ref {
  base_currency: Currency
  quote_currency: Currency
  /** How much of the quote currency one unit of the base buys, times 100,000,000. */
  rate_scaled: number
  effective_date: string
  quote_source: string
  prior_rate_scaled: number | null
  needs_approval: boolean
  /** The latest rate for its currencies that does not wait for a second person. */
  is_in_use: boolean
  is_current: boolean
  in_use_rate_scaled: number | null
  /** The last rate for its currencies that a second person approved. */
  reviewed_rate_scaled: number | null
  recorded_by: PersonRef
  recorded_at: string
  approved_by: PersonRef | null
  approved_at: string | null
  rejected_by: PersonRef | null
  rejected_at: string | null
  rejection_reason: string
}

export interface FxQuoteInput {
  base_currency: Currency
  quote_currency: Currency
  rate_scaled: number
  effective_date: string
  quote_source: string
}

export type FxTransferStatus = 'INITIATED' | 'APPROVED' | 'SETTLED' | 'CANCELLED'

export interface FxTransfer extends Ref {
  status: FxTransferStatus
  source_pool_id: string
  source_pool_code: string
  source_currency: Currency
  dest_pool_id: string
  dest_pool_code: string
  dest_currency: Currency
  rate_quote_id: string
  rate_scaled: number
  functional_rate_scaled: number | null
  rate_effective_date: string
  /** The server approves and settles a transfer only while its rates are recent. */
  is_rate_current: boolean
  /** The rate that has replaced its own for the same day. It can then be settled, but no longer approved. */
  corrected_rate_scaled: number | null
  corrected_functional_rate_scaled: number | null
  source_debited_minor: number
  source_wire_fee_minor: number
  intermediary_fee_minor: number
  net_converted_minor: number
  gross_dest_minor: number
  dest_receiving_fee_minor: number
  settled_dest_minor: number
  reference: string
  initiated_by: PersonRef
  initiated_at: string
  approved_by: PersonRef | null
  approved_at: string | null
  settled_by: PersonRef | null
  settled_at: string | null
  cancelled_by: PersonRef | null
  cancelled_at: string | null
  cancel_reason: string
  journal_batch_id: string | null
}

export interface FxTransferInput {
  source_pool_id: string
  dest_pool_id: string
  rate_quote_id: string
  /** The rate to shillings, only when neither pool holds them. */
  functional_quote_id: string | null
  source_debited_minor: number
  source_wire_fee_minor: number
  intermediary_fee_minor: number
  dest_receiving_fee_minor: number
  reference: string
}

/** Money that came into a pool at one moment, and what it cost. */
export interface FxLot {
  id: string
  fund_pool_id: string
  currency: Currency
  origin_currency: Currency
  movement_id: string | null
  acquired_on: string
  acquired_lot_minor: number
  acquired_origin_basis_minor: number
  acquired_functional_kes_minor: number
  remaining_lot_minor: number
  remaining_origin_basis_minor: number
  remaining_functional_kes_minor: number
}

export interface FxApi {
  listQuotes: (cursor: string | null, signal?: AbortSignal) => Promise<CursorPage<FxQuote>>
  /** The rate a new wire has to use, or null when none is in use. */
  latestQuote: (base: Currency, quote: Currency, signal?: AbortSignal) => Promise<FxQuote | null>
  recordQuote: (input: FxQuoteInput, options: WriteOptions) => Promise<FxQuote>
  approveQuote: (id: string, options: ChangeOptions) => Promise<FxQuote>
  rejectQuote: (id: string, reason: string, options: ChangeOptions) => Promise<FxQuote>

  listTransfers: (cursor: string | null, signal?: AbortSignal) => Promise<CursorPage<FxTransfer>>
  startTransfer: (input: FxTransferInput, options: WriteOptions) => Promise<FxTransfer>
  moveTransfer: (id: string, move: 'approve' | 'settle', options: ChangeOptions) => Promise<FxTransfer>
  cancelTransfer: (id: string, reason: string, options: ChangeOptions) => Promise<FxTransfer>

  /** Oldest first, which is the order they are spent in. */
  listLots: (poolId: string, cursor: string | null, signal?: AbortSignal) => Promise<CursorPage<FxLot>>
}
