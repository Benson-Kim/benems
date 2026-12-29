import { formatDate } from '@/lib/dates'
import type { Currency } from '@/lib/money'
import type { FxLot, FxQuote, FxQuoteInput, FxTransfer, FxTransferInput, FxTransferStatus } from '../api/fxTypes'
import type { FundPool, PersonRef, PoolMovement } from '../api/types'
import { minorOf } from './drafts'
import type { Badge } from './enums'
import {
  allocateFifoLotDraws,
  computeFxSettlement,
  FUNCTIONAL_CURRENCY,
  FX_RATE_SCALE,
  FxRefusedError,
  MAX_FX_RATE_SCALED,
  needsSecondPerson,
  type Basis,
  type BasisPart,
  type HeldBasis,
  type Settlement,
} from './fx'
import { moneyText } from './ledger'
import type { Confirmation } from './viewModels'

export const MAX_QUOTE_SOURCE = 100
export const NAMES_NOBODY = 'Never name a student or graduate in the text.'
const RATE_DECIMALS = 8
const LEAST_DECIMALS = 2

/** "129.50" as a whole number of hundred-millionths; null when it is not a rate. */
export function toRateScaled(typed: string): bigint | null {
  const match = /^\s*(\d{1,6})(?:\.(\d{0,8}))?\s*$/.exec(typed.replace(/,/g, ''))
  if (!match) return null
  const scaled = BigInt(match[1]) * FX_RATE_SCALE + BigInt((match[2] ?? '').padEnd(RATE_DECIMALS, '0'))
  return scaled > 0n && scaled <= MAX_FX_RATE_SCALED ? scaled : null
}

/** Exact, with no zeros at the end beyond two decimals. */
export function rateText(rateScaled: number): string {
  const scaled = BigInt(rateScaled)
  const decimals = (scaled % FX_RATE_SCALE).toString().padStart(RATE_DECIMALS, '0')
  return `${(scaled / FX_RATE_SCALE).toLocaleString('en-KE')}.${decimals.slice(0, LEAST_DECIMALS)}${decimals.slice(LEAST_DECIMALS).replace(/0+$/, '')}`
}

export const pairText = (q: Pick<FxQuote, 'base_currency' | 'quote_currency' | 'rate_scaled'>) =>
  `1 ${q.base_currency} = ${rateText(q.rate_scaled)} ${q.quote_currency}`

const neutral = 'bg-surface-muted text-ink-soft'
const waiting = 'bg-warning/10 text-warning'
const good = 'bg-success/10 text-success'

export const transferBadges: Record<FxTransferStatus, Badge> = {
  INITIATED: { label: 'Awaiting approval', tone: waiting },
  APPROVED: { label: 'Approved, not settled', tone: waiting },
  SETTLED: { label: 'Settled', tone: good },
  CANCELLED: { label: 'Cancelled', tone: neutral },
}

export function quoteBadge(q: FxQuote): Badge {
  if (!q.is_in_use) return { label: 'Awaiting approval', tone: waiting }
  return q.is_current ? { label: 'In use', tone: good } : { label: 'Out of date', tone: neutral }
}

const stepBy = (by: PersonRef | null, at: string | null) => (by && at ? `${by.name}, ${formatDate(at)}` : 'nobody on record')

function noteOn(t: FxTransfer, isStarter: boolean): string | null {
  if (!t.is_rate_current) return 'The exchange rate is more than 3 days old. Cancel this transfer and start a new one.'
  return isStarter ? 'You started this, so someone else approves and settles it.' : null
}

export interface TransferView {
  detail: string
  canApprove: boolean
  canSettle: boolean
  canCancel: boolean
  /** Why the person cannot take the next step, when that needs saying. */
  note: string | null
}

export function transferView(t: FxTransfer, accountId: string): TransferView {
  const isStarter = t.initiated_by.id === accountId
  const isOpen = t.status === 'INITIATED' || t.status === 'APPROVED'
  const past = [
    `Started by ${stepBy(t.initiated_by, t.initiated_at)}`,
    ...(t.approved_by ? [`Approved by ${stepBy(t.approved_by, t.approved_at)}`] : []),
    ...(t.settled_by ? [`Settled by ${stepBy(t.settled_by, t.settled_at)}`] : []),
    ...(t.cancelled_by ? [`Cancelled by ${stepBy(t.cancelled_by, t.cancelled_at)}: ${t.cancel_reason}`] : []),
  ]
  return {
    detail: past.join('. '),
    canApprove: t.status === 'INITIATED' && !isStarter && t.is_rate_current,
    canSettle: t.status === 'APPROVED' && !isStarter && t.is_rate_current,
    canCancel: isOpen,
    note: isOpen ? noteOn(t, isStarter) : null,
  }
}

const sent = (t: FxTransfer) => moneyText(BigInt(t.source_debited_minor), t.source_currency)
const received = (t: FxTransfer) => moneyText(BigInt(t.settled_dest_minor), t.dest_currency)

export const confirmApproveTransfer = (t: FxTransfer): Confirmation => ({
  title: 'Approve this transfer?',
  consequence: `${sent(t)} from ${t.source_pool_code} becomes ${received(t)} in ${t.dest_pool_code}. No money moves until it is settled.`,
  confirm: 'Approve',
})

export const confirmSettleTransfer = (t: FxTransfer): Confirmation => ({
  title: `Record that ${received(t)} arrived?`,
  consequence: `${sent(t)} leaves ${t.source_pool_code} and ${received(t)} is added to ${t.dest_pool_code} now. The ledger keeps it for good, so it cannot be undone.`,
  confirm: 'Settle',
  permanent: true,
})

export const confirmCancelTransfer = (t: FxTransfer): Confirmation => ({
  title: 'Cancel this transfer?',
  consequence: `${sent(t)} stays in ${t.source_pool_code}. This cannot be changed: a new transfer is needed instead. ${NAMES_NOBODY}`,
  confirm: 'Cancel transfer',
  permanent: true,
  asks: 'Reason',
})

export const confirmApproveQuote = (q: FxQuote): Confirmation => ({
  title: 'Approve this rate?',
  consequence: `${pairText(q)}, for ${formatDate(q.effective_date)}.${q.prior_rate_scaled === null ? ' There was no rate before it.' : ` The rate before it was ${rateText(q.prior_rate_scaled)}.`} Money is valued with it from then on.`,
  confirm: 'Approve',
})

export interface QuoteValues {
  base: Currency
  quote: Currency
  rate: string
  effectiveDate: string
  source: string
}

export function quoteInput(values: QuoteValues, today: string): FxQuoteInput {
  const rate = toRateScaled(values.rate)
  if (values.base === values.quote) throw new FxRefusedError('Choose two different currencies.')
  if (rate === null) throw new FxRefusedError('Enter a rate above zero, with at most eight decimals.')
  if (!values.effectiveDate) throw new FxRefusedError('Enter the day the rate was published for.')
  if (values.effectiveDate > today) throw new FxRefusedError('A rate cannot be recorded before its day.')
  if (!values.source.trim()) throw new FxRefusedError('Say where the rate was published, such as Central Bank of Kenya.')
  return { base_currency: values.base, quote_currency: values.quote, rate_scaled: Number(rate), effective_date: values.effectiveDate, quote_source: values.source.trim() }
}

/** What to expect before a rate is sent. The server also asks for approval when a rate replaces one in use. */
export function quoteNotice(typed: string, latest: FxQuote | null): string | null {
  const rate = toRateScaled(typed)
  if (rate === null) return null
  if (latest === null) return 'This is the first rate for these currencies, so someone else has to approve it.'
  return needsSecondPerson(BigInt(latest.rate_scaled), rate)
    ? `This is more than 5% from the last rate, ${rateText(latest.rate_scaled)}, so someone else has to approve it.`
    : null
}

export interface WireValues {
  sourceId: string
  destId: string
  amount: string
  wireFee: string
  intermediaryFee: string
  receivingFee: string
  reference: string
}

export const emptyWire: WireValues = { sourceId: '', destId: '', amount: '', wireFee: '', intermediaryFee: '', receivingFee: '', reference: '' }

export interface WireRates {
  /** Source currency against destination currency. */
  direct: FxQuote | null
  /** Source currency against shillings, needed when neither pool holds shillings. */
  functional: FxQuote | null
}

export const needsFunctionalRate = (source: FundPool, dest: FundPool) => source.currency !== FUNCTIONAL_CURRENCY && dest.currency !== FUNCTIONAL_CURRENCY

export function poolsProblem(source: FundPool | null, dest: FundPool | null): string | null {
  if (!source) return 'Choose the fund pool the money leaves.'
  if (!dest) return 'Choose the fund pool the money goes to.'
  return source.currency === dest.currency ? 'Choose two pools that hold different currencies.' : null
}

export interface WirePlan {
  settlement: Settlement
  input: FxTransferInput
}

const feeOf = (typed: string) => (typed.trim() ? minorOf(typed) : 0)

/** Works out a wire the way the server will. Refuses with a message for the person at the form. */
export function planWire(values: WireValues, source: FundPool, dest: FundPool, rates: WireRates): WirePlan {
  const pools = poolsProblem(source, dest)
  if (pools) throw new FxRefusedError(pools)
  if (!rates.direct) throw new FxRefusedError(`No ${source.currency} to ${dest.currency} rate is in use. Record one first.`)
  const isCrossed = needsFunctionalRate(source, dest)
  if (isCrossed && !rates.functional) throw new FxRefusedError(`No ${source.currency} to ${FUNCTIONAL_CURRENCY} rate is in use. Record one first.`)
  if ([rates.direct, ...(isCrossed ? [rates.functional] : [])].some((rate) => !rate?.is_current)) {
    throw new FxRefusedError('The exchange rate is more than 3 days old. Record a new one first.')
  }
  const input: FxTransferInput = {
    source_pool_id: source.id,
    dest_pool_id: dest.id,
    rate_quote_id: rates.direct.id,
    source_debited_minor: minorOf(values.amount),
    source_wire_fee_minor: feeOf(values.wireFee),
    intermediary_fee_minor: feeOf(values.intermediaryFee),
    dest_receiving_fee_minor: feeOf(values.receivingFee),
    reference: values.reference.trim(),
  }
  const settlement = computeFxSettlement({
    source: source.currency,
    dest: dest.currency,
    sourceDebitedMinor: BigInt(input.source_debited_minor),
    sourceWireFeeMinor: BigInt(input.source_wire_fee_minor),
    intermediaryFeeMinor: BigInt(input.intermediary_fee_minor),
    destReceivingFeeMinor: BigInt(input.dest_receiving_fee_minor),
    rateScaled: BigInt(rates.direct.rate_scaled),
    sourceFunctionalRateScaled: isCrossed && rates.functional ? BigInt(rates.functional.rate_scaled) : null,
  })
  return { settlement, input }
}

const heldIn = (lot: FxLot): HeldBasis => ({
  id: lot.id,
  remaining: {
    lotMinor: BigInt(lot.remaining_lot_minor),
    originMinor: BigInt(lot.remaining_origin_basis_minor),
    functionalMinor: BigInt(lot.remaining_functional_kes_minor),
  },
})

export interface PaymentPreview {
  parts: ReadonlyMap<string, BasisPart>
  /** What the payment costs, by the currency its money came from. */
  costs: readonly { currency: Currency; originMinor: bigint }[]
  functionalMinor: bigint
}

/** Which lots a payment would take from, given oldest first. */
export function previewPayment(lots: readonly FxLot[], amountMinor: bigint): PaymentPreview {
  const parts = allocateFifoLotDraws(lots.map(heldIn), amountMinor)
  const originOf = new Map(lots.map((lot) => [lot.id, lot.origin_currency]))
  const costs = new Map<Currency, bigint>()
  for (const { id, taken } of parts) {
    const currency = originOf.get(id)
    if (currency) costs.set(currency, (costs.get(currency) ?? 0n) + taken.originMinor)
  }
  return {
    parts: new Map(parts.map((part) => [part.id, part])),
    costs: [...costs].map(([currency, originMinor]) => ({ currency, originMinor })),
    functionalMinor: parts.reduce((sum, { taken }) => sum + taken.functionalMinor, 0n),
  }
}

/** What is left of the lots together. */
export const heldTogether = (lots: readonly FxLot[]): Basis =>
  lots.map(heldIn).reduce(
    (sum, { remaining }) => ({
      lotMinor: sum.lotMinor + remaining.lotMinor,
      originMinor: sum.originMinor + remaining.originMinor,
      functionalMinor: sum.functionalMinor + remaining.functionalMinor,
    }),
    { lotMinor: 0n, originMinor: 0n, functionalMinor: 0n },
  )

/** What a payment cost in the currencies its money came from; empty when that is the pool's own currency. */
export const costText = (m: Pick<PoolMovement, 'currency' | 'cost_basis'>): string =>
  m.cost_basis
    .filter((cost) => cost.origin_currency !== m.currency)
    .map((cost) => moneyText(BigInt(cost.origin_basis_minor), cost.origin_currency))
    .join(' and ')
