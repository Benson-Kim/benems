import type { Currency } from '@/lib/money'

// The browser's copy of the exchange and cost-basis rules in api/apps/finance/domain/fx.py, for previews only: the
// server's figures are the ones recorded. api/apps/finance/domain/fixtures/fx_ledger_vectors.json holds both to one
// result. Amounts are bigint because an amount times a rate is far beyond what a number holds exactly.

export const FX_RATE_SCALE = 100_000_000n
export const MAX_FX_RATE_SCALED = 10_000_000_000_000n
export const MAX_MINOR = 9_007_199_254_740_991n
export const FUNCTIONAL_CURRENCY: Currency = 'KES'
const REVIEWED_DEVIATION_BPS = 500n
const MAX_QUOTE_AGE_DAYS = 3
const DAY_MS = 86_400_000

const WIRE_FEE_ACCOUNT = '5810'
const CASH_ACCOUNTS: Readonly<Record<Currency, string>> = {
  KES: '1020-KES',
  USD: '1010-USD',
  EUR: '1015-EUR',
  GBP: '1016-GBP',
}

/** The rules turn this down. The message is written for the person at the form. */
export class FxRefusedError extends Error {
  override name = 'FxRefusedError'
}

const least = (a: bigint, b: bigint) => (a < b ? a : b)

export function roundRatioHalfEven(numerator: bigint, denominator: bigint): bigint {
  if (denominator <= 0n) throw new RangeError('A ratio needs a denominator above zero.')
  let quotient = numerator / denominator
  let remainder = numerator % denominator
  // Division here rounds toward zero; the rule is stated for rounding down.
  if (remainder < 0n) {
    quotient -= 1n
    remainder += denominator
  }
  const twice = 2n * remainder
  return twice > denominator || (twice === denominator && quotient % 2n !== 0n) ? quotient + 1n : quotient
}

function checkRate(rateScaled: bigint): bigint {
  if (rateScaled <= 0n || rateScaled > MAX_FX_RATE_SCALED) {
    throw new FxRefusedError('Enter an exchange rate above zero that is not too large to record.')
  }
  return rateScaled
}

export const convertMinor = (amountMinor: bigint, rateScaled: bigint) => roundRatioHalfEven(amountMinor * rateScaled, FX_RATE_SCALE)

/** A first quote has nothing to be compared with, so it is always checked by somebody else. */
export function needsSecondPerson(priorRateScaled: bigint | null, rateScaled: bigint): boolean {
  if (priorRateScaled === null) return true
  const change = rateScaled - priorRateScaled
  return (change < 0n ? -change : change) * 10_000n > REVIEWED_DEVIATION_BPS * priorRateScaled
}

/** Both are calendar days, such as "2027-03-01". */
export function quoteIsCurrent(effectiveDate: string, on: string): boolean {
  const age = (Date.parse(`${on}T00:00:00Z`) - Date.parse(`${effectiveDate}T00:00:00Z`)) / DAY_MS
  return age >= 0 && age <= MAX_QUOTE_AGE_DAYS
}

/** An amount held in a pool, with what it cost in the currency it came from and in the functional currency. */
export interface Basis {
  lotMinor: bigint
  originMinor: bigint
  functionalMinor: bigint
}

const minus = (a: Basis, b: Basis): Basis => ({
  lotMinor: a.lotMinor - b.lotMinor,
  originMinor: a.originMinor - b.originMinor,
  functionalMinor: a.functionalMinor - b.functionalMinor,
})

/** Leaves at least one unit of basis for the money that stays, and may be zero for a very small part. */
function partial(basisMinor: bigint, takenMinor: bigint, heldMinor: bigint): bigint {
  const most = basisMinor > 0n ? basisMinor - 1n : 0n
  return least(roundRatioHalfEven(basisMinor * takenMinor, heldMinor), most)
}

/** Whoever takes the last unit takes all the basis left, so the parts add up to the whole. */
function share(held: Basis, takenMinor: bigint): Basis {
  if (takenMinor === held.lotMinor) return held
  return {
    lotMinor: takenMinor,
    originMinor: partial(held.originMinor, takenMinor, held.lotMinor),
    functionalMinor: partial(held.functionalMinor, takenMinor, held.lotMinor),
  }
}

export interface SettlementLeg {
  accountCode: string
  currency: Currency
  side: 'DEBIT' | 'CREDIT'
  amountMinor: bigint
  functionalMinor: bigint
}

export interface SettlementInput {
  source: Currency
  dest: Currency
  sourceDebitedMinor: bigint
  sourceWireFeeMinor: bigint
  intermediaryFeeMinor: bigint
  destReceivingFeeMinor: bigint
  rateScaled: bigint
  /** needed only when neither side is the functional currency */
  sourceFunctionalRateScaled?: bigint | null
}

export interface Settlement {
  netConvertedMinor: bigint
  grossDestMinor: bigint
  settledDestMinor: bigint
  lotBasis: Basis
  legs: readonly SettlementLeg[]
}

function functionalRate({ source, dest, rateScaled, sourceFunctionalRateScaled: given }: SettlementInput): bigint {
  if (source !== FUNCTIONAL_CURRENCY && dest !== FUNCTIONAL_CURRENCY) {
    if (given == null) throw new FxRefusedError(`Give the ${source}/${FUNCTIONAL_CURRENCY} rate as well.`)
    return checkRate(given)
  }
  if (given != null) throw new FxRefusedError(`A transfer to or from ${FUNCTIONAL_CURRENCY} takes one rate only.`)
  return source === FUNCTIONAL_CURRENCY ? FX_RATE_SCALE : rateScaled
}

export function computeFxSettlement(input: SettlementInput): Settlement {
  const { source, dest, sourceDebitedMinor, sourceWireFeeMinor, intermediaryFeeMinor, destReceivingFeeMinor, rateScaled } = input
  if (source === dest) throw new FxRefusedError('Choose two different currencies.')
  checkRate(rateScaled)
  const toFunctional = functionalRate(input)
  if (sourceDebitedMinor <= 0n || sourceDebitedMinor > MAX_MINOR) {
    throw new FxRefusedError('Enter an amount above zero that is not too large to record.')
  }
  if (sourceWireFeeMinor < 0n || intermediaryFeeMinor < 0n || destReceivingFeeMinor < 0n) {
    throw new FxRefusedError('A fee cannot be below zero.')
  }

  const net = sourceDebitedMinor - sourceWireFeeMinor - intermediaryFeeMinor
  if (net <= 0n) throw new FxRefusedError('The fees leave nothing to convert.')
  const gross = convertMinor(net, rateScaled)
  const settled = gross - destReceivingFeeMinor
  if (settled <= 0n) throw new FxRefusedError('The receiving fee and the rate leave nothing to settle.')

  const convertedFunctional = convertMinor(net, toFunctional)
  const received: Basis = { lotMinor: gross, originMinor: net, functionalMinor: convertedFunctional }
  const receivingFee = destReceivingFeeMinor > 0n ? share(received, destReceivingFeeMinor) : null
  const lotBasis = receivingFee ? minus(received, receivingFee) : received

  const sourceFees = [sourceWireFeeMinor, intermediaryFeeMinor]
    .filter((fee) => fee > 0n)
    .map((fee): SettlementLeg => ({ accountCode: WIRE_FEE_ACCOUNT, currency: source, side: 'DEBIT', amountMinor: fee, functionalMinor: convertMinor(fee, toFunctional) }))
  const legs: SettlementLeg[] = [
    {
      accountCode: CASH_ACCOUNTS[source],
      currency: source,
      side: 'CREDIT',
      amountMinor: sourceDebitedMinor,
      functionalMinor: sourceFees.reduce((sum, fee) => sum + fee.functionalMinor, convertedFunctional),
    },
    ...sourceFees,
    { accountCode: `1095-${source}`, currency: source, side: 'DEBIT', amountMinor: net, functionalMinor: convertedFunctional },
    { accountCode: `1095-${dest}`, currency: dest, side: 'CREDIT', amountMinor: gross, functionalMinor: convertedFunctional },
    ...(receivingFee
      ? [{ accountCode: WIRE_FEE_ACCOUNT, currency: dest, side: 'DEBIT' as const, amountMinor: destReceivingFeeMinor, functionalMinor: receivingFee.functionalMinor }]
      : []),
    { accountCode: CASH_ACCOUNTS[dest], currency: dest, side: 'DEBIT', amountMinor: settled, functionalMinor: lotBasis.functionalMinor },
  ]
  if (lotBasis.originMinor <= 0n || legs.some((leg) => leg.functionalMinor <= 0n)) {
    throw new FxRefusedError('This amount, or one of its fees, is too small to value.')
  }
  if (legs.some((leg) => leg.amountMinor > MAX_MINOR || leg.functionalMinor > MAX_MINOR)) {
    throw new FxRefusedError('This transfer is too large to record.')
  }
  return { netConvertedMinor: net, grossDestMinor: gross, settledDestMinor: settled, lotBasis, legs }
}

export interface HeldBasis {
  id: string
  remaining: Basis
}

export interface BasisPart {
  id: string
  taken: Basis
  left: Basis
}

function takeInOrder(held: readonly HeldBasis[], amountMinor: bigint, tooMuch: string): BasisPart[] {
  if (amountMinor <= 0n) throw new FxRefusedError('Enter an amount above zero.')
  const parts: BasisPart[] = []
  let wanted = amountMinor
  for (const { id, remaining } of held) {
    if (wanted === 0n) break
    if (remaining.lotMinor === 0n) continue
    const taken = share(remaining, least(wanted, remaining.lotMinor))
    parts.push({ id, taken, left: minus(remaining, taken) })
    wanted -= taken.lotMinor
  }
  if (wanted > 0n) throw new FxRefusedError(tooMuch)
  return parts
}

/** Lots are given oldest first. */
export const allocateFifoLotDraws = (lots: readonly HeldBasis[], amountMinor: bigint) =>
  takeInOrder(lots, amountMinor, 'This fund pool does not hold enough for that amount.')

/** Draws are given in the order they were made. The last is undone first, so the oldest lots stay used up. */
export const allocateTelescopingRestoration = (draws: readonly HeldBasis[], amountMinor: bigint) =>
  takeInOrder([...draws].reverse(), amountMinor, 'This refund is larger than what is left of the payment.')
