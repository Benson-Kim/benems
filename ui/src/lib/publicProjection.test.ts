import { describe, expect, it } from 'vitest'
import type { GraduateRow } from './graduates'
import { project, suppressSharedTotal, suppressionThreshold } from './publicProjection'

const rows = (groups: Record<string, number>) =>
  Object.entries(groups).flatMap(([group, count]) =>
    Array.from({ length: count }, (_, i) => ({ id: `${group}-${i}`, group }) as unknown as GraduateRow),
  )

const groupOf = (g: GraduateRow) => (g as unknown as { group: string }).group

describe('public projection suppression', () => {
  it('labels primary and complementary suppressed cells identically and hides both values', () => {
    const table = project('By group', 'test', rows({ A: 10, B: 2, C: 7 }), groupOf)
    const hidden = table.cells.filter((c) => c.suppressed !== null)
    expect(hidden.map((c) => c.label).sort()).toEqual(['B', 'C'])
    expect(hidden.every((c) => c.suppressed === 'Suppressed' && c.value === null)).toBe(true)
    expect(table.cells.find((c) => c.label === 'A')).toEqual({ label: 'A', value: 10, suppressed: null })
    expect(table.total).toBe(19)
  })

  it('never leaves a single hidden cell that the total would reveal', () => {
    const cases: Record<string, number>[] = [{ A: 9, B: 1 }, { A: 6, B: 8, C: 3 }, { A: 20, B: 4, C: 30, D: 12 }]
    for (const groups of cases) {
      const table = project('t', 'd', rows(groups), groupOf)
      const hidden = table.cells.filter((c) => c.suppressed)
      if (table.total !== null && hidden.length > 0) expect(hidden.length).toBeGreaterThanOrEqual(2)
    }
  })

  it('hides the total itself below the threshold and uses no reason-specific labels', () => {
    const table = project('t', 'd', rows({ A: suppressionThreshold - 2, B: 1 }), groupOf)
    expect(table.total).toBeNull()
    const labels = new Set(table.cells.map((c) => c.suppressed))
    expect([...labels]).toEqual(['Suppressed'])
    expect(JSON.stringify(table)).not.toMatch(/Below threshold|Protects another cell/)
  })
})

describe('public projection total suppression', () => {
  it('hides the total when it would reconstruct the hidden cells exactly', () => {
    const table = project('t', 'd', rows({ A: 1, B: 5 }), groupOf)
    expect(table.cells.every((c) => c.suppressed === 'Suppressed' && c.value === null)).toBe(true)
    expect(table.total).toBeNull()
  })

  it('hides the total when it is under twice the threshold and any cell is hidden', () => {
    const table = project('t', 'd', rows({ A: 6, B: 2, C: 1 }), groupOf)
    expect(table.cells.some((c) => c.suppressed)).toBe(true)
    expect(table.total).toBeNull()
  })

  it('keeps the total when nothing is hidden', () => {
    expect(project('t', 'd', rows({ A: 5, B: 5 }), groupOf).total).toBe(10)
  })

  it('hides the shared total in every table once any table hides it', () => {
    const cohort = rows({ A: 1, B: 11 })
    const halves = (g: GraduateRow) => (Number(g.id.split('-')[1]) % 2 === 0 ? 'Even' : 'Odd')
    const byGroup = project('by group', 'd', cohort, groupOf)
    const byHalf = project('by half', 'd', cohort, halves)
    expect([byGroup.total, byHalf.total]).toEqual([null, 12])
    expect(suppressSharedTotal([byGroup, byHalf]).map((t) => t.total)).toEqual([null, null])
  })

  it('leaves totals alone when every table shows them', () => {
    const cohort = rows({ A: 10, B: 2, C: 7 })
    const tables = suppressSharedTotal([project('a', 'd', cohort, groupOf), project('b', 'd', cohort, () => 'All')])
    expect(tables.map((t) => t.total)).toEqual([19, 19])
  })
})
