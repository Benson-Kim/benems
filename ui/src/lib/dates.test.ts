import { describe, expect, it } from 'vitest'
import { addDays, daysInMonth, isoOfDisplay, isoOfMask, maskOfIso, partsOfIso, weekdayOf } from './dates'
import { formatDateMask } from './masks'

describe('date helpers', () => {
  it('round-trips the typed form', () => {
    expect(maskOfIso('2025-04-15')).toBe('15 / 04 / 2025')
    expect(isoOfMask('15 / 04 / 2025')).toBe('2025-04-15')
    expect(maskOfIso('')).toBe('')
  })
  it('refuses half-typed and impossible dates', () => {
    expect(isoOfMask('15 / 04 / 20')).toBeNull()
    expect(isoOfMask('31 / 02 / 2025')).toBeNull()
    expect(partsOfIso('2025-13-01')).toBeNull()
    expect(isoOfMask('29 / 02 / 2024')).toBe('2024-02-29')
  })
  it('reads the shown form', () => {
    expect(isoOfDisplay('15 Apr 2025')).toBe('2025-04-15')
    expect(isoOfDisplay('2 May 2025')).toBe('2025-05-02')
    expect(isoOfDisplay('Today')).toBeUndefined()
    expect(isoOfDisplay('dd/mm/yyyy')).toBeUndefined()
  })
  it('counts months and weekdays', () => {
    expect(daysInMonth(2024, 1)).toBe(29)
    expect(daysInMonth(2026, 11)).toBe(31)
    expect(weekdayOf(2026, 11, 19)).toBe(6)
  })
  it('steps across month and year ends', () => {
    expect(addDays('2026-12-31', 1)).toBe('2027-01-01')
    expect(addDays('2026-03-01', -1)).toBe('2026-02-28')
  })
})

describe('formatDateMask', () => {
  it('adds the separators as digits arrive', () => {
    expect(formatDateMask('15')).toBe('15')
    expect(formatDateMask('150')).toBe('15 / 0')
    expect(formatDateMask('15042025')).toBe('15 / 04 / 2025')
    expect(formatDateMask('15 / 04 / 20251')).toBe('15 / 04 / 2025')
  })
})
