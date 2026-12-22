import { describe, expect, it } from 'vitest'
import { applySort, dayTimestamp, gradeRank, nextSort, sizeInBytes, sortRows } from './sort'

describe('sortRows', () => {
  it('orders text naturally and ignores case', () => {
    const rows = ['form 10', 'Form 2', 'form 1']
    expect(sortRows(rows, (r) => r, 'asc')).toEqual(['form 1', 'Form 2', 'form 10'])
    expect(sortRows(rows, (r) => r, 'desc')).toEqual(['form 10', 'Form 2', 'form 1'])
  })

  it('orders numbers by value and keeps blanks and NaN last both ways', () => {
    const rows = [{ n: 3 }, { n: null }, { n: Number.NaN }, { n: 10 }, { n: 1 }]
    expect(sortRows(rows, (r) => r.n, 'asc').map((r) => r.n)).toEqual([1, 3, 10, null, Number.NaN])
    expect(sortRows(rows, (r) => r.n, 'desc').map((r) => r.n)).toEqual([10, 3, 1, null, Number.NaN])
  })

  it('keeps the original order of ties', () => {
    const rows = [{ k: 'a', id: 1 }, { k: 'b', id: 2 }, { k: 'a', id: 3 }]
    expect(sortRows(rows, (r) => r.k, 'asc').map((r) => r.id)).toEqual([1, 3, 2])
  })

  it('keeps whitespace-only strings last both ways and ignores leading spaces', () => {
    const rows = ['  Bob', '   ', 'Alice', '']
    expect(sortRows(rows, (r) => r, 'asc')).toEqual(['Alice', '  Bob', '   ', ''])
    expect(sortRows(rows, (r) => r, 'desc')).toEqual(['  Bob', 'Alice', '   ', ''])
  })

  it('orders non-finite numbers without NaN comparator instability', () => {
    const rows = [
      { n: Number.POSITIVE_INFINITY, id: 1 },
      { n: 5, id: 2 },
      { n: Number.POSITIVE_INFINITY, id: 3 },
      { n: Number.NEGATIVE_INFINITY, id: 4 },
    ]
    expect(sortRows(rows, (r) => r.n, 'asc').map((r) => r.id)).toEqual([4, 2, 1, 3])
    expect(sortRows(rows, (r) => r.n, 'desc').map((r) => r.id)).toEqual([1, 3, 2, 4])
  })

  it('maintains a strict weak ordering across mixed numbers and negative numeric strings', () => {
    const mixed: (number | string)[] = ['-5', -2, -10, '-10']
    expect(sortRows(mixed, (v) => v, 'asc')).toEqual([-10, -2, '-5', '-10'])
    expect(sortRows(mixed, (v) => v, 'desc')).toEqual(['-10', '-5', -2, -10])
  })
})

describe('nextSort', () => {
  it('cycles ascending, descending, off', () => {
    const asc = nextSort(null, 'name')
    expect(asc).toEqual({ key: 'name', dir: 'asc' })
    const desc = nextSort(asc, 'name')
    expect(desc).toEqual({ key: 'name', dir: 'desc' })
    expect(nextSort(desc, 'name')).toBeNull()
    expect(nextSort(desc, 'school')).toEqual({ key: 'school', dir: 'asc' })
  })
})

describe('applySort', () => {
  const rows = [{ n: 'b' }, { n: 'a' }]
  const values = { name: (r: { n: string }) => r.n }
  it('orders by the named value', () => {
    expect(applySort(rows, { key: 'name', dir: 'asc' }, values)).toEqual([{ n: 'a' }, { n: 'b' }])
  })
  it('keeps the order with no sort or an unknown key, without changing the input', () => {
    expect(applySort(rows, null, values)).toEqual(rows)
    expect(applySort(rows, { key: 'nope', dir: 'asc' }, values)).toEqual(rows)
    expect(applySort(rows, { key: 'toString', dir: 'asc' }, values)).toEqual(rows)
    expect(applySort(rows, { key: 'constructor', dir: 'asc' }, values)).toEqual(rows)
    expect(applySort(rows, { key: 'name', dir: 'sideways' as 'asc' }, values)).toEqual(rows)
    expect(rows[0].n).toBe('b')
  })
})

describe('shown dates and sizes', () => {
  it('reads dates, times and the "Sept" spelling', () => {
    expect(dayTimestamp('15 Jan 2023')).toBe(Date.UTC(2023, 0, 15))
    expect(dayTimestamp('3 Sept 2024')).toBe(Date.UTC(2024, 8, 3))
    expect(dayTimestamp('15 Apr 2025', '2:30 PM')).toBe(Date.UTC(2025, 3, 15, 14, 30))
    expect(dayTimestamp('15 Apr 2025', '2:30PM')).toBe(Date.UTC(2025, 3, 15, 14, 30))
    expect(dayTimestamp('15 Apr 2025', '12:05 AM')).toBe(Date.UTC(2025, 3, 15, 0, 5))
    expect(dayTimestamp('15 apr 2025', '14:30')).toBe(Date.UTC(2025, 3, 15, 14, 30))
    expect(dayTimestamp('15 Apr 2025', '25:99')).toBe(Date.UTC(2025, 3, 15))
    expect(dayTimestamp('31 Feb 2025')).toBeNull()
    expect(dayTimestamp('15 Jan 2023 extra')).toBeNull()
    expect(dayTimestamp('0x10 Jan 2023')).toBeNull()
    expect(dayTimestamp('15 Jan! 2023')).toBeNull()
    expect(dayTimestamp('15 Janky 2025')).toBeNull()
    expect(dayTimestamp('not a date')).toBeNull()
  })
  it('reads file sizes and rejects malformed strings', () => {
    expect(sizeInBytes('245 KB')).toBe(245 * 1024)
    expect(sizeInBytes('1.2 MB')).toBe(1.2 * 1024 ** 2)
    expect(sizeInBytes('12.3.4 KB')).toBeNull()
    expect(sizeInBytes('10 KB extra')).toBeNull()
    expect(sizeInBytes('big')).toBeNull()
  })
  it('ranks letter grades with + above plain above -', () => {
    const grades = ['E', 'B-', 'A', 'B+', 'C', 'A-', 'B', 'C+', 'D-', 'D+', 'D', 'C-']
    expect(sortRows(grades, gradeRank, 'asc')).toEqual([
      'A', 'A-', 'B+', 'B', 'B-', 'C+', 'C', 'C-', 'D+', 'D', 'D-', 'E',
    ])
    expect(gradeRank('B+ (78%)')).toBeLessThan(gradeRank('B (75%)')!)
    expect(gradeRank('B (79%)')).toBeLessThan(gradeRank('B (71%)')!)
    expect(gradeRank('B (75%)')).toBeLessThan(gradeRank('B- (72%)')!)
    expect(gradeRank('Pass')).toBeNull()
    expect(gradeRank('Abc')).toBeNull()
  })
})
