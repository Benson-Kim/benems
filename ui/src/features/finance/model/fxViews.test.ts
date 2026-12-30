import { describe, expect, it } from 'vitest'
import { aLot, aQuote, aTransfer } from '../testFx'
import { ME, OTHER } from '../testLedger'
import { aPool } from '../testRecords'
import { FX_RATE_SCALE } from './fx'
import {
  confirmApproveQuote,
  confirmApproveTransfer,
  confirmRejectQuote,
  confirmSettleTransfer,
  costText,
  emptyWire,
  isWaiting,
  lotOrigin,
  planWire,
  previewPayment,
  quoteBadge,
  quoteHistory,
  quoteInput,
  quoteNotice,
  quoteSaved,
  rateText,
  toRateScaled,
  transferTerms,
  transferView,
} from './fxViews'

const dollars = aPool({ id: 'usd', code: 'DOLLARS', currency: 'USD', balance_minor: 500_000 })
const shillings = aPool()
const euros = aPool({ id: 'eur', currency: 'EUR' })

describe('rates as text', () => {
  it.each([
    ['129.5', 12_950_000_000n],
    ['0.00772201', 772_201n],
    ['100,000', 100_000n * FX_RATE_SCALE],
    ['0', null],
    ['100000.00000001', null],
    ['1.123456789', null],
    ['-1', null],
    ['', null],
  ])('reads %s', (typed, scaled) => expect(toRateScaled(typed)).toBe(scaled))

  it.each([
    [12_950_000_000, '129.50'],
    [772_201, '0.00772201'],
    [10_000_000_000_000, '100,000.00'],
  ])('writes %i', (scaled, text) => expect(rateText(scaled)).toBe(text))
})

describe('recording a rate', () => {
  const values = { base: 'USD', quote: 'KES', rate: '129.50', effectiveDate: '2026-03-10', source: ' Central bank ' } as const

  it('sends whole numbers and trimmed words', () => {
    expect(quoteInput(values, '2026-03-10')).toEqual({ base_currency: 'USD', quote_currency: 'KES', rate_scaled: 12_950_000_000, effective_date: '2026-03-10', quote_source: 'Central bank' })
  })

  it.each([
    [{ quote: 'USD' as const }, 'two different currencies'],
    [{ rate: 'about 129' }, 'rate above zero'],
    [{ effectiveDate: '2026-03-11' }, 'before its day'],
    [{ source: '  ' }, 'where the rate was published'],
  ])('refuses %o', (change, message) => expect(() => quoteInput({ ...values, ...change }, '2026-03-10')).toThrow(message))

  it('says when a second person will be needed', () => {
    const day = '2026-03-11'
    expect(quoteNotice('129.50', day, null)).toContain('first rate')
    expect(quoteNotice('135.97', day, aQuote())).toBeNull()
    expect(quoteNotice('135.98', day, aQuote())).toContain('more than 5% from the last rate, 129.50')
    expect(quoteNotice('', day, null)).toBeNull()
    expect(quoteNotice('129.50', '2026-03-10', aQuote())).toContain('10 Mar 2026 is in use already')
    const crept = aQuote({ rate_scaled: 13_500_000_000 })
    expect(quoteNotice('135.97', day, crept)).toBeNull()
    expect(quoteNotice('135.98', day, crept)).toContain('that a second person approved, 129.50')
    expect(quoteNotice('123.02', day, aQuote({ rate_scaled: 12_400_000_000 }))).toContain('that a second person approved')
  })

  it('says after it is sent whether it waits', () => {
    expect(quoteSaved(aQuote({ approved_by: null }))).toContain('Someone else has to approve it')
    expect(quoteSaved(aQuote({ needs_approval: false, approved_by: null }))).toContain('needs no approval')
  })

  it('tells rates that wait, are in use or are old apart', () => {
    const labels = [aQuote({ is_in_use: false, approved_by: null }), aQuote(), aQuote({ is_in_use: false }), aQuote({ is_current: false })].map((q) => quoteBadge(q).label)
    expect(labels).toEqual(['Awaiting approval', 'In use', 'Earlier rate', 'Out of date'])
  })

  it('takes a rate that was turned down out of the queue, with the reason', () => {
    const refused = aQuote({ is_in_use: false, approved_by: null, rejected_by: ME, rejected_at: '2026-03-10T09:00:00Z', rejection_reason: 'Wrong day' })
    expect([isWaiting(refused), quoteBadge(refused).label]).toEqual([false, 'Turned down'])
    expect(quoteHistory(refused)).toBe(`Recorded by ${OTHER.name}, turned down by ${ME.name}: Wrong day`)
    expect(confirmRejectQuote(refused)).toMatchObject({ permanent: true, asks: 'Reason' })
  })

  it('compares a waiting rate with the one in use at that moment', () => {
    const waiting = aQuote({ rate_scaled: 13_600_000_000, prior_rate_scaled: null, approved_by: null })
    expect(confirmApproveQuote(waiting).consequence).toContain('The rate in use is 129.50')
    expect(confirmApproveQuote(waiting).consequence).not.toContain('second person')
    expect(confirmApproveQuote({ ...waiting, in_use_rate_scaled: null, reviewed_rate_scaled: null }).consequence).toContain('No rate is in use')
  })

  it('names the last reviewed rate when small steps have moved away from it', () => {
    const waiting = aQuote({ rate_scaled: 13_990_000_000, in_use_rate_scaled: 13_460_000_000, approved_by: null })
    expect(confirmApproveQuote(waiting).consequence).toContain('The rate in use is 134.60. The last rate that a second person approved is 129.50.')
  })
})

describe('who takes the next step of a wire', () => {
  it('is never the person who started it', () => {
    const mine = transferView(aTransfer({ initiated_by: ME }), ME.id)
    expect(mine).toMatchObject({ canApprove: false, canSettle: false, canCancel: true })
    expect(mine.note).toContain('someone else approves and settles')
    expect(transferView(aTransfer(), ME.id)).toMatchObject({ canApprove: true, canSettle: false, note: null })
    const approved = aTransfer({ status: 'APPROVED', approved_by: ME, approved_at: '2026-03-10T09:00:00Z' })
    expect(transferView(approved, ME.id)).toMatchObject({ canApprove: false, canSettle: true })
    expect(transferView(approved, OTHER.id).canSettle).toBe(false)
  })

  it('is only to cancel it once its rate is too old', () => {
    for (const status of ['INITIATED', 'APPROVED'] as const) {
      const late = transferView(aTransfer({ status, is_rate_current: false }), ME.id)
      expect(late).toMatchObject({ canApprove: false, canSettle: false, canCancel: true })
      expect(late.note).toContain('Cancel this transfer and start a new one')
    }
    expect(transferView(aTransfer({ status: 'SETTLED', is_rate_current: false }), ME.id).note).toBeNull()
  })

  it('is not to approve it once its rate was corrected, and to compare it with the bank once it is approved', () => {
    const corrected = { corrected_rate_scaled: 12_950_000_000, rate_scaled: 13_450_000_000 }
    const both = 'The exchange rate was corrected after this was started: 1 USD = 129.50 KES, not 134.50.'
    const waiting = transferView(aTransfer(corrected), ME.id)
    expect(waiting).toMatchObject({ canApprove: false, canCancel: true, note: `${both} Cancel this transfer and start a new one.` })
    const approved = aTransfer({ ...corrected, status: 'APPROVED', approved_by: ME, approved_at: '2026-03-10T09:00:00Z' })
    expect(transferView(approved, ME.id)).toMatchObject({ canSettle: true, note: `${both} Compare the amount with the bank before it is settled.` })
    expect(transferView(approved, OTHER.id).note).toContain('someone else approves and settles')
    expect(confirmSettleTransfer(approved).consequence).toContain(`${both} Settle it only if the bank paid KES 125,762.50.`)
    expect(transferView(aTransfer({ ...corrected, status: 'SETTLED' }), ME.id).note).toBeNull()
  })

  it('names a corrected rate to shillings too', () => {
    const crossed = aTransfer({ dest_currency: 'EUR', rate_scaled: 90_000_000, functional_rate_scaled: 13_450_000_000, corrected_functional_rate_scaled: 12_950_000_000 })
    expect(transferView(crossed, ME.id)).toMatchObject({ canApprove: false })
    expect(transferView(crossed, ME.id).note).toContain('1 USD = 129.50 KES, not 134.50.')
  })

  it('ends once it is settled or cancelled', () => {
    for (const status of ['SETTLED', 'CANCELLED'] as const) {
      expect(transferView(aTransfer({ status }), ME.id)).toMatchObject({ canApprove: false, canSettle: false, canCancel: false })
    }
    const consequence = confirmSettleTransfer(aTransfer())
    expect(consequence.permanent).toBe(true)
    expect(consequence.consequence).toContain('USD 1,000.00 leaves DOLLARS and KES 125,762.50 is added to GENERAL')
  })
})

describe('what a second person checks', () => {
  it.each([
    ['approving', confirmApproveTransfer],
    ['settling', confirmSettleTransfer],
  ])('has the rate, its day and every fee before %s', (_, question) => {
    const { consequence } = question(aTransfer({ intermediary_fee_minor: 500_000 }))
    expect(consequence).toContain('Rate of 10 Mar 2026: 1 USD = 129.50 KES. Fees: sending bank USD 25.00, intermediary bank USD 5,000.00, receiving bank KES 500.00.')
  })

  it('names no fee of nothing, and the rate to shillings when neither pool holds them', () => {
    const free = { source_wire_fee_minor: 0, dest_receiving_fee_minor: 0 }
    expect(transferTerms(aTransfer(free))).toBe('Rate of 10 Mar 2026: 1 USD = 129.50 KES. No fees')
    const crossed = aTransfer({ ...free, dest_currency: 'EUR', rate_scaled: 90_000_000, functional_rate_scaled: 12_950_000_000 })
    expect(transferTerms(crossed)).toBe('Rate of 10 Mar 2026: 1 USD = 0.90 EUR. Valued at 1 USD = 129.50 KES. No fees')
  })
})

describe('planning a wire', () => {
  const values = { ...emptyWire, sourceId: 'usd', destId: 'pool-1', amount: '1,000.00', wireFee: '25', receivingFee: '500', reference: ' SWIFT 77 ' }
  const rates = { direct: aQuote(), functional: null }

  it('works out what the server records', () => {
    const { input, settlement } = planWire(values, dollars, shillings, rates)
    expect(input).toEqual({
      source_pool_id: 'usd',
      dest_pool_id: 'pool-1',
      rate_quote_id: 'q-1',
      functional_quote_id: null,
      source_debited_minor: 100_000,
      source_wire_fee_minor: 2_500,
      intermediary_fee_minor: 0,
      dest_receiving_fee_minor: 50_000,
      reference: 'SWIFT 77',
    })
    expect([settlement.netConvertedMinor, settlement.grossDestMinor, settlement.settledDestMinor]).toEqual([97_500n, 12_626_250n, 12_576_250n])
  })

  it('names the rate to shillings it was valued with when neither pool holds them', () => {
    const crossed = { direct: aQuote({ quote_currency: 'EUR', rate_scaled: 90_000_000 }), functional: aQuote({ id: 'q-2' }) }
    expect(planWire(values, dollars, euros, crossed).input).toMatchObject({ rate_quote_id: 'q-1', functional_quote_id: 'q-2' })
  })

  it.each([
    ['one currency', () => planWire(values, dollars, aPool({ id: 'other', currency: 'USD' }), rates), 'different currencies'],
    ['no rate', () => planWire(values, dollars, shillings, { ...rates, direct: null }), 'No USD to KES rate is in use'],
    ['no rate to euros', () => planWire(values, dollars, { ...shillings, currency: 'EUR' }, { direct: null, functional: aQuote() }), 'No USD to EUR rate is in use'],
    ['no rate to shillings', () => planWire(values, dollars, { ...shillings, currency: 'EUR' }, { direct: aQuote({ quote_currency: 'EUR' }), functional: null }), 'No USD to KES rate is in use'],
    ['an old rate', () => planWire(values, dollars, shillings, { ...rates, direct: aQuote({ is_current: false }) }), 'more than 3 days old'],
    ['no rate to shillings', () => planWire(values, dollars, euros, { direct: aQuote({ quote_currency: 'EUR', rate_scaled: 90_000_000 }), functional: null }), 'No USD to KES rate'],
    ['no amount', () => planWire({ ...values, amount: '' }, dollars, shillings, rates), 'above zero'],
    ['fees above the amount', () => planWire({ ...values, wireFee: '1,000' }, dollars, shillings, rates), 'nothing to convert'],
  ])('refuses %s', (_, plan, message) => expect(plan).toThrow(message))
})

describe('what a payment takes', () => {
  const lots = [aLot({ id: 'old', origin_currency: 'KES', remaining_lot_minor: 50_000, remaining_origin_basis_minor: 50_000, remaining_functional_kes_minor: 50_000 }), aLot({ id: 'new' })]

  it('comes out of the oldest lot first and carries its cost', () => {
    const { parts, costs, functionalMinor } = previewPayment(lots, 114_750n)
    expect([...parts].map(([id, { taken }]) => [id, taken.lotMinor])).toEqual([
      ['old', 50_000n],
      ['new', 64_750n],
    ])
    expect(costs).toEqual([
      { currency: 'KES', originMinor: 50_000n },
      { currency: 'USD', originMinor: 500n },
    ])
    expect(functionalMinor).toBe(114_750n)
  })

  it('is refused when the lots do not hold it', () => expect(() => previewPayment(lots, 179_501n)).toThrow('does not hold enough'))

  it('is shown whole on a movement, once any of the money came from another currency', () => {
    const own = { origin_currency: 'KES', origin_basis_minor: 50_000, functional_kes_minor: 50_000 } as const
    const bought = { origin_currency: 'USD', origin_basis_minor: 500, functional_kes_minor: 64_750 } as const
    expect(costText({ currency: 'KES', cost_basis: [own] })).toBe('')
    expect(costText({ currency: 'KES', cost_basis: [own, bought] })).toBe('KES 500.00 and USD 5.00')
  })

  it('says where each amount came from', () => {
    expect([aLot(), aLot({ origin_currency: 'KES' }), aLot({ origin_currency: 'KES', movement_id: null })].map(lotOrigin)).toEqual(['From USD', 'Deposit', 'Held before'])
  })
})
