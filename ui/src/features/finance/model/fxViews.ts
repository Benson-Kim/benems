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
  type BasisPart,
  type HeldBasis,
  type Settlement,
} from './fx'
import { moneyText } from './ledger'
import { NO_NAMES } from './ledgerViews'
import type { Confirmation } from './viewModels'

export const MAX_QUOTE_SOURCE = 100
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

export const isWaiting = (q: Pick<FxQuote, 'needs_approval' | 'approved_by' | 'rejected_by'>) => q.needs_approval && q.approved_by === null && q.rejected_by === null

export function quoteBadge(q: FxQuote): Badge {
  if (q.rejected_by) return { label: 'Turned down', tone: neutral }
  if (isWaiting(q)) return { label: 'Awaiting approval', tone: waiting }
  if (!q.is_current) return { label: 'Out of date', tone: neutral }
  return q.is_in_use ? { label: 'In use', tone: good } : { label: 'Earlier rate', tone: neutral }
}

export const quoteHistory = (q: FxQuote): string =>
  [
    `Recorded by ${q.recorded_by.name}`,
    ...(q.approved_by ? [`approved by ${q.approved_by.name}`] : []),
    ...(q.rejected_by ? [`turned down by ${q.rejected_by.name}: ${q.rejection_reason}`] : []),
  ].join(', ')

const stepBy = (by: PersonRef | null, at: string | null) => (by && at ? `${by.name}, ${formatDate(at)}` : 'nobody on record')

const rateFrom = (t: FxTransfer, quote_currency: Currency, rate_scaled: number) => pairText({ base_currency: t.source_currency, quote_currency, rate_scaled })

/** Both rates, when one that a transfer uses was replaced for the same day; null when none was. */
export function correctionText(t: FxTransfer): string | null {
  const replaced = [
    [t.dest_currency, t.corrected_rate_scaled, t.rate_scaled],
    [FUNCTIONAL_CURRENCY, t.corrected_functional_rate_scaled, t.functional_rate_scaled],
  ] as const
  const told = replaced.flatMap(([currency, right, used]) => (right === null || used === null ? [] : [`${rateFrom(t, currency, right)}, not ${rateText(used)}`]))
  return told.length > 0 ? `The exchange rate was corrected after this was started: ${told.join('; ')}.` : null
}

function noteOn(t: FxTransfer, isStarter: boolean): string | null {
  const again = 'Cancel this transfer and start a new one.'
  if (!t.is_rate_current) return `The exchange rate is more than 3 days old. ${again}`
  const correction = correctionText(t)
  if (correction && t.status === 'INITIATED') return `${correction} ${again}`
  const notes = [...(correction ? [`${correction} Compare the amount with the bank before it is settled.`] : []), ...(isStarter ? ['You started this, so someone else approves and settles it.'] : [])]
  return notes.length > 0 ? notes.join(' ') : null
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
    canApprove: t.status === 'INITIATED' && !isStarter && t.is_rate_current && correctionText(t) === null,
    canSettle: t.status === 'APPROVED' && !isStarter && t.is_rate_current,
    canCancel: isOpen,
    note: isOpen ? noteOn(t, isStarter) : null,
  }
}

const sent = (t: FxTransfer) => moneyText(BigInt(t.source_debited_minor), t.source_currency)
const received = (t: FxTransfer) => moneyText(BigInt(t.settled_dest_minor), t.dest_currency)

/** Every figure a second person has to check, beyond what leaves and what arrives. */
export function transferTerms(t: FxTransfer): string {
  const fees = [
    ['sending bank', t.source_wire_fee_minor, t.source_currency],
    ['intermediary bank', t.intermediary_fee_minor, t.source_currency],
    ['receiving bank', t.dest_receiving_fee_minor, t.dest_currency],
  ] as const
  const charged = fees.filter(([, minor]) => minor > 0).map(([bank, minor, currency]) => `${bank} ${moneyText(BigInt(minor), currency)}`)
  return [
    `Rate of ${formatDate(t.rate_effective_date)}: ${rateFrom(t, t.dest_currency, t.rate_scaled)}`,
    ...(t.functional_rate_scaled === null ? [] : [`Valued at ${rateFrom(t, FUNCTIONAL_CURRENCY, t.functional_rate_scaled)}`]),
    charged.length > 0 ? `Fees: ${charged.join(', ')}` : 'No fees',
  ].join('. ')
}

export const confirmApproveTransfer = (t: FxTransfer): Confirmation => ({
  title: 'Approve this transfer?',
  consequence: `${sent(t)} from ${t.source_pool_code} becomes ${received(t)} in ${t.dest_pool_code}. ${transferTerms(t)}. No money moves until it is settled.`,
  confirm: 'Approve',
})

const compareWithBank = (t: FxTransfer) => {
  const correction = correctionText(t)
  return correction ? `${correction} Settle it only if the bank paid ${received(t)}. If it paid something else, cancel this transfer and start a new one. ` : ''
}

export const confirmSettleTransfer = (t: FxTransfer): Confirmation => ({
  title: `Record that ${received(t)} arrived?`,
  consequence: `${compareWithBank(t)}${sent(t)} leaves ${t.source_pool_code} and ${received(t)} is added to ${t.dest_pool_code} now. ${transferTerms(t)}. The ledger keeps it for good, so it cannot be undone.`,
  confirm: 'Settle',
  permanent: true,
})

export const confirmCancelTransfer = (t: FxTransfer): Confirmation => ({
  title: 'Cancel this transfer?',
  consequence: `${sent(t)} stays in ${t.source_pool_code}. This cannot be changed: a new transfer is needed instead.`,
  confirm: 'Cancel transfer',
  permanent: true,
  asks: 'Reason',
  hint: NO_NAMES,
})

/** Named when rates that needed no approval have moved away from it, since that can be why this one waits. */
const lastReviewed = (q: FxQuote) =>
  q.reviewed_rate_scaled === null || q.reviewed_rate_scaled === q.in_use_rate_scaled ? '' : ` The last rate that a second person approved is ${rateText(q.reviewed_rate_scaled)}.`

export const confirmApproveQuote = (q: FxQuote): Confirmation => ({
  title: 'Approve this rate?',
  consequence: `${pairText(q)}, for ${formatDate(q.effective_date)}.${q.in_use_rate_scaled === null ? ' No rate is in use for these currencies.' : ` The rate in use is ${rateText(q.in_use_rate_scaled)}.`}${lastReviewed(q)} Money of that day, and of the 3 days after it, is valued with it unless a later rate is in use.`,
  confirm: 'Approve',
})

export const confirmRejectQuote = (q: FxQuote): Confirmation => ({
  title: 'Turn down this rate?',
  consequence: `${pairText(q)}, for ${formatDate(q.effective_date)}, will never be used. It stays in the list with your reason. This cannot be changed: the rate has to be recorded again instead.`,
  confirm: 'Turn down',
  permanent: true,
  asks: 'Reason',
  hint: NO_NAMES,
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
  if (rate === null) throw new FxRefusedError('Enter a rate above zero and up to 100,000, with at most eight decimals.')
  if (!values.effectiveDate) throw new FxRefusedError('Enter the day the rate was published for.')
  if (values.effectiveDate > today) throw new FxRefusedError('A rate cannot be recorded before its day.')
  if (!values.source.trim()) throw new FxRefusedError('Say where the rate was published, such as Central Bank of Kenya.')
  return { base_currency: values.base, quote_currency: values.quote, rate_scaled: Number(rate), effective_date: values.effectiveDate, quote_source: values.source.trim() }
}

/** Why a rate will wait for a second person, told before it is sent; null when it will not. */
export function quoteNotice(typed: string, day: string, latest: FxQuote | null): string | null {
  const rate = toRateScaled(typed)
  if (rate === null) return null
  if (latest === null) return 'This is the first rate for these currencies, so someone else has to approve it.'
  if (day && day <= latest.effective_date) return `A rate for ${formatDate(latest.effective_date)} is in use already, so someone else has to approve this one.`
  if (needsSecondPerson(BigInt(latest.rate_scaled), rate)) return `This is more than 5% from the last rate, ${rateText(latest.rate_scaled)}, so someone else has to approve it.`
  return latest.reviewed_rate_scaled !== null && needsSecondPerson(BigInt(latest.reviewed_rate_scaled), rate)
    ? `This is more than 5% from the last rate that a second person approved, ${rateText(latest.reviewed_rate_scaled)}, so someone else has to approve it.`
    : null
}

export const quoteSaved = (q: FxQuote) =>
  isWaiting(q) ? `${pairText(q)} is recorded. Someone else has to approve it before it is used.` : `${pairText(q)} is recorded and needs no approval.`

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

/** Which rate a wire still needs, or null when it has them all. */
export function missingRate(source: FundPool, dest: FundPool, rates: WireRates): string | null {
  if (!rates.direct) return `No ${source.currency} to ${dest.currency} rate is in use.`
  if (needsFunctionalRate(source, dest) && !rates.functional) return `No ${source.currency} to ${FUNCTIONAL_CURRENCY} rate is in use.`
  return null
}

/** Works out a wire the way the server will. Refuses with a message for the person at the form. */
export function planWire(values: WireValues, source: FundPool, dest: FundPool, rates: WireRates): WirePlan {
  const pools = poolsProblem(source, dest)
  if (pools) throw new FxRefusedError(pools)
  const missing = missingRate(source, dest, rates)
  if (missing || !rates.direct) throw new FxRefusedError(`${missing} Record one first.`)
  const isCrossed = needsFunctionalRate(source, dest)
  if ([rates.direct, ...(isCrossed ? [rates.functional] : [])].some((rate) => !rate?.is_current)) {
    throw new FxRefusedError('The exchange rate is more than 3 days old. Record a new one first.')
  }
  const input: FxTransferInput = {
    source_pool_id: source.id,
    dest_pool_id: dest.id,
    rate_quote_id: rates.direct.id,
    functional_quote_id: isCrossed && rates.functional ? rates.functional.id : null,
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

/** What a payment cost, by the currency its money came from; empty when all of it was the pool's own. */
export const costText = (m: Pick<PoolMovement, 'currency' | 'cost_basis'>): string =>
  m.cost_basis.every((cost) => cost.origin_currency === m.currency)
    ? ''
    : m.cost_basis.map((cost) => moneyText(BigInt(cost.origin_basis_minor), cost.origin_currency)).join(' and ')

export const lotOrigin = (lot: Pick<FxLot, 'movement_id' | 'currency' | 'origin_currency'>): string => {
  if (lot.movement_id === null) return 'Held before'
  return lot.origin_currency === lot.currency ? 'Deposit' : `From ${lot.origin_currency}`
}
