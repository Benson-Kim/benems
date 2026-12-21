import { describe, expect, it } from 'vitest'
import { applySort, dayTimestamp, nextSort, sizeInBytes, sortRows } from './sort'

describe('sortRows', () => {
  it('orders text naturally and ignores case', () => {
    const rows = ['form 10', 'Form 2', 'form 1']
    expect(sortRows(rows, (r) => r, 'asc')).toEqual(['form 1', 'Form 2', 'form 10'])
    expect(sortRows(rows, (r) => r, 'desc')).toEqual(['form 10', 'Form 2', 'form 1'])
  })

  it('orders numbers by value and keeps blanks last both ways', () => {
    const rows = [{ n: 3 }, { n: null }, { n: 10 }, { n: 1 }]
    expect(sortRows(rows, (r) => r.n, 'asc').map((r) => r.n)).toEqual([1, 3, 10, null])
    expect(sortRows(rows, (r) => r.n, 'desc').map((r) => r.n)).toEqual([10, 3, 1, null])
  })

  it('keeps the original order of ties', () => {
    const rows = [{ k: 'a', id: 1 }, { k: 'b', id: 2 }, { k: 'a', id: 3 }]
    expect(sortRows(rows, (r) => r.k, 'asc').map((r) => r.id)).toEqual([1, 3, 2])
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
    expect(rows[0].n).toBe('b')
  })
})

describe('shown dates and sizes', () => {
  it('reads dates, times and the "Sept" spelling', () => {
    expect(dayTimestamp('15 Jan 2023')).toBe(Date.UTC(2023, 0, 15))
    expect(dayTimestamp('3 Sept 2024')).toBe(Date.UTC(2024, 8, 3))
    expect(dayTimestamp('15 Apr 2025', '2:30 PM')).toBe(Date.UTC(2025, 3, 15, 14, 30))
    expect(dayTimestamp('15 Apr 2025', '12:05 AM')).toBe(Date.UTC(2025, 3, 15, 0, 5))
    expect(dayTimestamp('not a date')).toBeNull()
  })
  it('reads file sizes', () => {
    expect(sizeInBytes('245 KB')).toBe(245 * 1024)
    expect(sizeInBytes('1.2 MB')).toBe(1.2 * 1024 ** 2)
    expect(sizeInBytes('big')).toBeNull()
  })
})
