import { describe, expect, it } from 'vitest'
import { toMinor } from './eventBudgets'
import { formatAmount, formatCount, formatDecimal, formatPhoneKE } from './masks'

describe('formatAmount', () => {
  it('groups thousands and keeps two decimals', () => {
    expect(formatAmount('1234567.891')).toBe('1,234,567.89')
    expect(formatAmount('KSh 15000')).toBe('15,000')
    expect(formatAmount('12.')).toBe('12.')
    expect(formatAmount('')).toBe('')
  })
  it('folds a second point into the decimals', () => {
    expect(formatAmount('1.2.3')).toBe('1.23')
  })
  it('stays readable by toMinor', () => {
    expect(toMinor(formatAmount('1234567.5'))).toBe(123456750)
    expect(toMinor(formatAmount('9999999999999'))).toBe(99999999999900)
  })
})

describe('formatCount', () => {
  it('keeps digits only', () => {
    expect(formatCount('1a2 3.4')).toBe('1234')
    expect(formatCount('-5')).toBe('5')
  })
})

describe('formatDecimal', () => {
  it('limits the decimals', () => {
    expect(formatDecimal('7.56', 1)).toBe('7.5')
    expect(formatDecimal('a10', 1)).toBe('10')
  })
})

describe('formatPhoneKE', () => {
  it('formats every common way of typing a Kenyan number', () => {
    expect(formatPhoneKE('0722456789')).toBe('+254 722 456 789')
    expect(formatPhoneKE('+254722456789')).toBe('+254 722 456 789')
    expect(formatPhoneKE('722 456 789 000')).toBe('+254 722 456 789')
    expect(formatPhoneKE('7224')).toBe('+254 722 4')
    expect(formatPhoneKE('')).toBe('')
  })
  it('lets the country code be typed key by key without doubling it', () => {
    let field = ''
    for (const key of '+254711223344') field = formatPhoneKE(field + key)
    expect(field).toBe('+254 711 223 344')
  })
  it('lets the local form be typed key by key', () => {
    let field = ''
    for (const key of '0711223344') field = formatPhoneKE(field + key)
    expect(field).toBe('+254 711 223 344')
  })
  it('steps back cleanly when deleting', () => {
    expect(formatPhoneKE('+254 ')).toBe('+254')
    expect(formatPhoneKE('+25')).toBe('+25')
  })
  it('is stable when re-applied to its own output', () => {
    expect(formatPhoneKE('+254 722 456 789')).toBe('+254 722 456 789')
    expect(formatPhoneKE('+254 7')).toBe('+254 7')
  })
})
