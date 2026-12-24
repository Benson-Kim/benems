import { describe, expect, it } from 'vitest'
import { addDays, daysInMonth, formatDate, formatDateTime, formatDaysAgo, isoOf, isoOfDisplay, isoOfMask, localTodayIso, maskOfIso, orgTodayIso, partsOfIso, weekdayOf } from './dates'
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
    expect(partsOfIso('0000-01-01')).toBeNull()
    expect(isoOfMask('29 / 02 / 2024')).toBe('2024-02-29')
  })
  it('pads 4-digit years and avoids the JS 1900-offset quirk for years < 100', () => {
    expect(isoOf(50, 0, 1)).toBe('0050-01-01')
    expect(partsOfIso('0050-01-01')).toEqual({ year: 50, month: 0, day: 1 })
    expect(maskOfIso('0050-01-01')).toBe('01 / 01 / 0050')
    expect(addDays('0050-01-01', 1)).toBe('0050-01-02')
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
  it('steps across month and year ends and guards non-finite deltas', () => {
    expect(addDays('2026-12-31', 1)).toBe('2027-01-01')
    expect(addDays('2026-03-01', -1)).toBe('2026-02-28')
    expect(addDays('2026-03-01', Number.NaN)).toBe('2026-03-01')
    expect(addDays('2026-03-01', Number.POSITIVE_INFINITY)).toBe('2026-03-01')
    expect(formatDaysAgo(-3)).toBe('today')
    expect(formatDaysAgo(1.8)).toBe('1 day ago')
    expect(formatDaysAgo(Number.NaN)).toBe('today')
  })
  it('handles invalid and impossible dates gracefully in formatDate/formatDateTime and formats localTodayIso', () => {
    expect(formatDate('not-a-date')).toBe('not-a-date')
    expect(formatDate('2025-02-31')).toBe('2025-02-31')
    expect(formatDateTime('not-a-date')).toBe('not-a-date')
    expect(localTodayIso()).toMatch(/^\d{4}-\d{2}-\d{2}$/)
  })
})

describe('organization dates', () => {
  it('gives the East Africa date, which runs three hours ahead of UTC', () => {
    expect(orgTodayIso(new Date('2026-12-31T20:59:59Z'))).toBe('2026-12-31')
    expect(orgTodayIso(new Date('2026-12-31T21:00:00Z'))).toBe('2027-01-01')
    expect(orgTodayIso(new Date('2026-03-01T00:30:00Z'))).toBe('2026-03-01')
  })

  it('formats timestamps in East Africa Time and calendar dates without shifting them', () => {
    expect(formatDateTime('2026-12-23T21:30:00Z')).toBe('24 Dec 2026, 00:30 EAT')
    expect(formatDate('2026-12-23T21:30:00Z')).toBe('24 Dec 2026')
    expect(formatDate('2026-12-23')).toBe('23 Dec 2026')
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
