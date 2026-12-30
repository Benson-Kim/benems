import { describe, expect, it } from 'vitest'
import type { Currency } from '@/lib/money'
import {
  allocateFifoLotDraws,
  allocateTelescopingRestoration,
  computeFxSettlement,
  FxRefusedError,
  needsSecondPerson,
  quoteIsCurrent,
  roundRatioHalfEven,
  type Basis,
  type HeldBasis,
} from './fx'

interface BasisRow {
  lot: string
  origin: string
  functional: string
}
interface PartsCase {
  name: string
  held: ({ id: string } & BasisRow)[]
  amount: string
  expected: { id: string; taken: BasisRow; left: BasisRow }[] | null
}
interface Vectors {
  rounding: { name: string; numerator: string; denominator: string; expected: string }[]
  settlements: {
    name: string
    source: Currency
    dest: Currency
    source_debited: string
    source_wire_fee: string
    intermediary_fee: string
    dest_receiving_fee: string
    rate: string
    source_functional_rate: string | null
    expected: {
      net_converted: string
      gross_dest: string
      settled_dest: string
      lot_basis: BasisRow
      legs: { account: string; currency: Currency; side: string; amount: string; functional: string }[]
    } | null
  }[]
  draws: PartsCase[]
  restorations: PartsCase[]
  second_person: { name: string; prior: string | null; rate: string; expected: boolean }[]
  quote_age: { name: string; effective_date: string; on: string; expected: boolean }[]
}

const files = import.meta.glob<string>('../../../../../api/apps/finance/domain/fixtures/fx_ledger_vectors.json', { query: '?raw', import: 'default', eager: true })
const vectors = JSON.parse(Object.values(files)[0]) as Vectors

const basis = ({ lot, origin, functional }: BasisRow): Basis => ({ lotMinor: BigInt(lot), originMinor: BigInt(origin), functionalMinor: BigInt(functional) })

describe('the exchange rules agree with the server', () => {
  it.each(vectors.rounding)('rounds: $name', ({ numerator, denominator, expected }) => {
    expect(roundRatioHalfEven(BigInt(numerator), BigInt(denominator))).toBe(BigInt(expected))
  })

  it.each(vectors.settlements)('settles: $name', (row) => {
    const settle = () =>
      computeFxSettlement({
        source: row.source,
        dest: row.dest,
        sourceDebitedMinor: BigInt(row.source_debited),
        sourceWireFeeMinor: BigInt(row.source_wire_fee),
        intermediaryFeeMinor: BigInt(row.intermediary_fee),
        destReceivingFeeMinor: BigInt(row.dest_receiving_fee),
        rateScaled: BigInt(row.rate),
        sourceFunctionalRateScaled: row.source_functional_rate === null ? null : BigInt(row.source_functional_rate),
      })
    if (row.expected === null) {
      expect(settle).toThrow(FxRefusedError)
      return
    }
    expect(settle()).toEqual({
      netConvertedMinor: BigInt(row.expected.net_converted),
      grossDestMinor: BigInt(row.expected.gross_dest),
      settledDestMinor: BigInt(row.expected.settled_dest),
      lotBasis: basis(row.expected.lot_basis),
      legs: row.expected.legs.map((leg) => ({
        accountCode: leg.account,
        currency: leg.currency,
        side: leg.side,
        amountMinor: BigInt(leg.amount),
        functionalMinor: BigInt(leg.functional),
      })),
    })
  })

  const agrees = (allocate: (held: readonly HeldBasis[], amount: bigint) => unknown, { held, amount, expected }: PartsCase) => {
    const run = () => allocate(held.map((row) => ({ id: row.id, remaining: basis(row) })), BigInt(amount))
    if (expected === null) expect(run).toThrow(FxRefusedError)
    else expect(run()).toEqual(expected.map(({ id, taken, left }) => ({ id, taken: basis(taken), left: basis(left) })))
  }

  it.each(vectors.draws)('draws: $name', (row) => agrees(allocateFifoLotDraws, row))
  it.each(vectors.restorations)('restores: $name', (row) => agrees(allocateTelescopingRestoration, row))

  it.each(vectors.second_person)('asks for a second person: $name', ({ prior, rate, expected }) => {
    expect(needsSecondPerson(prior === null ? null : BigInt(prior), BigInt(rate))).toBe(expected)
  })

  it.each(vectors.quote_age)('judges the age of a quote: $name', ({ effective_date, on, expected }) => {
    expect(quoteIsCurrent(effective_date, on)).toBe(expected)
  })
})
