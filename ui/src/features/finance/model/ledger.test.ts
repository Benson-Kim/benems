import { describe, expect, it } from 'vitest'
import { currencies, type Currency } from '@/lib/money'
import serverMoney from '../../../../../api/apps/platform/domain/money.py?raw'
import serverLedger from '../../../../../api/apps/finance/domain/ledger.py?raw'
import {
  accountCategories,
  balanceProblem,
  balancesOf,
  functionalExpenseClasses,
  heldOn,
  moneyText,
  netAssetClasses,
  reversalOf,
  sourceLabels,
  type Amounts,
} from './ledger'

const debit = (minor: number, currency: Currency = 'KES'): Amounts => ({ currency, debit_minor: minor, credit_minor: 0 })
const credit = (minor: number, currency: Currency = 'KES'): Amounts => ({ currency, debit_minor: 0, credit_minor: minor })

describe('whether an entry balances', () => {
  it('accepts equal debits and credits in every currency', () => {
    expect(balanceProblem([debit(500), credit(200), credit(300), debit(7, 'USD'), credit(7, 'USD')])).toBeNull()
  })

  it.each([
    ['one line', [debit(500)], 'at least two lines'],
    ['no amount', [debit(0), credit(0)], 'above zero'],
    ['part of a cent', [debit(1.5), credit(1.5)], 'above zero'],
    ['both sides', [{ currency: 'KES', debit_minor: 5, credit_minor: 5 }, debit(5)], 'above zero'],
    ['short debits', [debit(400), credit(500)], 'Debits are short by KES 1.00.'],
    ['short credits', [debit(500), credit(400)], 'Credits are short by KES 1.00.'],
    ['two currencies', [debit(500, 'USD'), credit(500)], 'KES 5.00'],
    ['too many lines', Array.from({ length: 101 }, () => debit(1)), '100 lines'],
  ] as [string, Amounts[], string][])('says what is wrong with %s', (_, lines, message) => {
    expect(balanceProblem(lines)).toContain(message)
  })

  it('adds up exactly past what a number can hold', () => {
    const most = Number.MAX_SAFE_INTEGER
    expect(balancesOf([debit(most), debit(most), debit(1), credit(most)])).toEqual([{ currency: 'KES', debit: 2n * BigInt(most) + 1n, credit: BigInt(most) }])
    expect(balanceProblem([debit(most), debit(most), credit(most), credit(most - 1)])).toBe('Credits are short by KES 0.01.')
  })
})

describe('undoing an entry', () => {
  it('swaps every line in its place, and twice is the entry again', () => {
    const lines = [
      { ...debit(500), account_code: '5810' },
      { ...credit(500), account_code: '2010' },
    ]
    const undone = reversalOf(lines)
    expect(undone).toEqual([
      { ...credit(500), account_code: '5810' },
      { ...debit(500), account_code: '2010' },
    ])
    expect(balanceProblem(undone)).toBeNull()
    expect(reversalOf(undone)).toEqual(lines)
  })
})

describe('amounts in words', () => {
  it.each([
    [0n, 'KES 0.00'],
    [5n, 'KES 0.05'],
    [-123_456n, '-KES 1,234.56'],
    [900_719_925_474_099_301n, 'KES 9,007,199,254,740,993.01'],
  ])('writes %s', (minor, text) => {
    expect(moneyText(minor, 'KES')).toBe(text)
  })

  it('shows what an account holds on its own side', () => {
    expect(heldOn('DEBIT', '700', '200')).toBe(500n)
    expect(heldOn('CREDIT', '9007199254740993', '0')).toBe(-9_007_199_254_740_993n)
  })
})

it('the server knows every currency too', () => {
  for (const currency of currencies) expect(serverMoney).toContain(`${currency} = "${currency}"`)
})

it.each([...accountCategories, ...netAssetClasses, ...functionalExpenseClasses, ...Object.keys(sourceLabels)])('the server knows %s too', (name) => {
  expect(serverLedger).toContain(`${name} = "${name}"`)
})
