import { describe, expect, it } from 'vitest'
import { toMinor } from './eventBudgets'
import { formatAmount, formatCount, formatDecimal, formatPhone, formatPhoneKE } from './masks'

describe('formatAmount', () => {
  it('groups thousands and keeps two decimals', () => {
    expect(formatAmount('1234567.891')).toBe('1,234,567.89')
    expect(formatAmount('KSh 15000')).toBe('15,000')
    expect(formatAmount('12.')).toBe('12.')
    expect(formatAmount('')).toBe('')
  })
  it('normalizes a leading decimal point so toMinor accepts it', () => {
    expect(formatAmount('.5')).toBe('0.5')
    expect(formatAmount('.')).toBe('0.')
    expect(toMinor(formatAmount('.5'))).toBe(50)
    expect(toMinor(formatAmount('12.'))).toBe(1200)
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
    expect(formatCount('00042')).toBe('42')
    expect(formatCount('00')).toBe('0')
  })
})

describe('formatDecimal', () => {
  it('limits the decimals, normalizes leading dot, caps whole digits, and handles places <= 0', () => {
    expect(formatDecimal('7.56', 1)).toBe('7.5')
    expect(formatDecimal('.5', 1)).toBe('0.5')
    expect(formatDecimal('123456789012345.6', 1)).toBe('123456789012.6')
    expect(formatDecimal('a10', 1)).toBe('10')
    expect(formatDecimal('7.56', 0)).toBe('7')
  })
})

describe('formatPhone', () => {
  it('keeps the digits of a number from another country', () => {
    expect(formatPhone('+44 7700 900123')).toBe('+44 7700 900123')
    let field = ''
    for (const key of '+256772123456') field = formatPhone(field + key)
    expect(field).toBe('+256772123456')
  })

  it('follows the Kenyan form for every other number', () => {
    expect(formatPhone('0722456789')).toBe('+254 722 456 789')
    let field = ''
    for (const key of '+254711223344') field = formatPhone(field + key)
    expect(field).toBe('+254 711 223 344')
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
  it('lets the 00254 international prefix be typed key by key without corruption', () => {
    let field = ''
    for (const key of '00254711223344') field = formatPhoneKE(field + key)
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
