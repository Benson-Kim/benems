import { describe, expect, it } from 'vitest'
import { amountText, formatMoney, toMinor } from './money'

describe('money', () => {
  it('avoids negative zero and non-finite outputs in formatMoney and amountText', () => {
    expect(formatMoney(-0, 'KES')).toBe('KES 0.00')
    expect(formatMoney(Number.NaN, 'USD')).toBe('USD 0.00')
    expect(amountText(-0)).toBe('0.00')
    expect(amountText(Number.POSITIVE_INFINITY)).toBe('0.00')
  })

  it('accepts trailing decimals and rejects negative or malformed strings in toMinor', () => {
    expect(toMinor('1,250.')).toBe(125000)
    expect(toMinor('0.5')).toBe(50)
    expect(toMinor('-10')).toBeNull()
    expect(toMinor('12.345')).toBeNull()
  })
})
