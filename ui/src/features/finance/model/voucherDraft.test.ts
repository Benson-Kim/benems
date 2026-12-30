import { describe, expect, it } from 'vitest'
import type { FiscalYear } from '../api/ledgerTypes'
import { anAccount, aPeriod, aVoucher } from '../testLedger'
import { accountsForVouchers, amountsOf, dayWithin, draftOf, draftProblem, needsRate, periodsForVouchers, voucherInput } from './voucherDraft'

const march = aPeriod()
const TODAY = '2026-03-10'

describe('writing a voucher', () => {
  it('starts today, in the month that is running, with a debit and a credit', () => {
    const draft = draftOf(null, [march], TODAY)
    expect(draft).toMatchObject({ periodId: 'p-3', day: TODAY })
    expect(draft.lines.map((line) => line.side)).toEqual(['Debit', 'Credit'])
    expect(draftOf(null, [march], '2026-07-01')).toMatchObject({ periodId: '', day: '' })
  })

  it('reads a saved draft back to the same voucher', () => {
    const { description, fiscal_period_id, accounting_date } = aVoucher()
    expect(voucherInput(draftOf(aVoucher(), [march]), false)).toEqual({
      description,
      fiscal_period_id,
      accounting_date,
      lines: [
        { account_id: 'fees', currency: 'KES', debit_minor: 90_000 },
        { account_id: 'owed', currency: 'KES', credit_minor: 90_000 },
      ],
    })
  })

  it('seals a voucher for people who are cleared, and says nothing of a seal for others', () => {
    const sealed = draftOf(aVoucher({ is_safeguarding_sealed: true }), [march])
    expect(voucherInput(sealed, true).is_safeguarding_sealed).toBe(true)
    expect(voucherInput({ ...sealed, isSealed: false }, true).is_safeguarding_sealed).toBe(false)
    expect(voucherInput(draftOf(null, [march], TODAY), false)).not.toHaveProperty('is_safeguarding_sealed')
  })

  it('knows when an amount needs an exchange rate', () => {
    const { lines } = draftOf(aVoucher(), [march])
    expect(needsRate(lines)).toBe(false)
    expect(needsRate([lines[0], { ...lines[1], currency: 'USD' }])).toBe(true)
  })

  it('says what is missing before it is sent', () => {
    const good = draftOf(aVoucher(), [march])
    expect(draftProblem(good, [march])).toBeNull()
    expect(draftProblem({ ...good, description: ' ' }, [march])).toContain('what this voucher is for')
    expect(draftProblem(good, [])).toContain('fiscal period')
    expect(draftProblem({ ...good, day: '2026-04-01' }, [march])).toContain('date within')
    expect(draftProblem({ ...good, lines: [{ ...good.lines[0], accountId: '' }] }, [march])).toContain('account')
    expect(draftProblem({ ...good, lines: [{ ...good.lines[0], amount: '0' }] }, [march])).toContain('above zero')
  })

  it('counts an amount that is still being typed as nothing', () => {
    expect(amountsOf([{ key: 0, accountId: '', side: 'Credit', currency: 'USD', amount: 'x' }])).toEqual([{ currency: 'USD', debit_minor: 0, credit_minor: 0 }])
  })

  it('offers only periods and accounts that take vouchers', () => {
    const periods = [
      march,
      aPeriod({ id: 'soft', status: 'SOFT_CLOSE', takes_entries: false }),
      aPeriod({ id: 'hard', status: 'HARD_CLOSED', takes_entries: false }),
      aPeriod({ id: 'over', takes_entries: false, reopen_expires_at: '2026-01-01T00:00:00Z' }),
    ]
    const year: FiscalYear = { id: 'y-1', version: 1, name: '2026', starts_on: '2026-01-01', ends_on: '2026-12-31', periods }
    expect(periodsForVouchers([year]).map((p) => p.id)).toEqual(['p-3', 'soft'])
    const accounts = [anAccount(), anAccount({ id: 'bank', is_system_control: true }), anAccount({ id: 'header', is_posting_allowed: false })]
    expect(accountsForVouchers(accounts).map((a) => a.id)).toEqual(['fees'])
  })

  it('moves the date into the period that is chosen', () => {
    expect(dayWithin(march, TODAY)).toBe(TODAY)
    expect(dayWithin(march, '2026-05-05')).toBe('2026-03-31')
  })
})
