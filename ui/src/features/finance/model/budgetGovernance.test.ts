import { describe, expect, it } from 'vitest'
import {
  ceilingsAfter,
  headroomOf,
  isWaitingFor,
  MAX_MINOR_VIREMENT_BPS,
  MAX_VARIANCE_BPS,
  movableOf,
  moveProblem,
  NO_RESTRICTION,
  overrideLeft,
  powersOf,
  restrictionProblem,
  restrictionText,
  sourcesFor,
  tierOf,
  waterfallOf,
  type LineFigures,
} from './budgetGovernance'
import { amountUpTo, budgetLinesProblem, budgetTermsProblem, typedMinor } from './validation'

const line = (own: Partial<LineFigures> = {}): LineFigures => ({
  original_approved_minor: 1_000_000,
  approved_minor: 1_000_000,
  variance_override_minor: 0,
  encumbered_minor: 0,
  disbursed_minor: 0,
  cumulative_virement_out_minor: 0,
  ...own,
})

describe('budget ceilings', () => {
  it('holds the same limits as the server', () => {
    const files = import.meta.glob<string>('../../../../../api/apps/finance/domain/budget_governance.py', { query: '?raw', import: 'default', eager: true })
    const [server] = Object.values(files)
    const limit = (name: string) => Number(new RegExp(`^${name} = ([\\d_]+)$`, 'm').exec(server)?.[1].replaceAll('_', ''))
    expect([limit('MAX_VARIANCE_BPS'), limit('MAX_MINOR_VIREMENT_BPS')]).toEqual([MAX_VARIANCE_BPS, MAX_MINOR_VIREMENT_BPS])
  })

  it('draws parts that fill the whole bar, and an empty bar for a ceiling of nothing', () => {
    const parts = waterfallOf(line({ variance_override_minor: 100_000, encumbered_minor: 330_000, disbursed_minor: 220_000 }))
    expect(parts.map((part) => part.minor)).toEqual([220_000, 330_000, 550_000])
    expect(parts.reduce((sum, part) => sum + part.percent, 0)).toBeCloseTo(100)
    expect(waterfallOf(line({ approved_minor: 0 })).every((part) => part.percent === 0)).toBe(true)
  })

  it('does not count an override as money that can move', () => {
    const over = line({ variance_override_minor: 150_000, encumbered_minor: 1_050_000 })
    expect([headroomOf(over), movableOf(over), overrideLeft(over)]).toEqual([100_000, 0, 0])
    expect(overrideLeft(line({ approved_minor: 333 }))).toBe(49)
  })
})

describe('moving money', () => {
  const move = { source: line(), target: line(), amount: 100_000, isSameCommittee: true, smallMax: 100_000 }

  it('asks for a motion once moves out of a line pass a tenth of it, or the limit of the budget', () => {
    expect(tierOf(move)).toBe('INTRA_MINOR')
    expect(tierOf({ ...move, smallMax: 99_999 })).toBe('INTRA_MAJOR')
    expect(tierOf({ ...move, amount: 50_000, source: line({ cumulative_virement_out_minor: 50_001 }) })).toBe('INTRA_MAJOR')
    expect(tierOf({ ...move, amount: 1, isSameCommittee: false })).toBe('CROSS_COMMITTEE')
  })

  it('stays exact where plain numbers would round', () => {
    const large = 9_007_199_254_740_990
    expect(tierOf({ ...move, source: line({ original_approved_minor: large }), amount: large / 10, smallMax: large })).toBe('INTRA_MINOR')
    expect(tierOf({ ...move, source: line({ original_approved_minor: large }), amount: large / 10 + 1, smallMax: large })).toBe('INTRA_MAJOR')
  })

  it('waits for one committee at a time', () => {
    const sides = { source: { workspace_id: 'w-1' }, target: { workspace_id: 'w-2' } }
    const waits = (status: 'PROPOSED' | 'SOURCE_APPROVED' | 'EXECUTED') => ['w-1', 'w-2'].map((id) => isWaitingFor({ status, ...sides }, id))
    expect(waits('PROPOSED')).toEqual([true, false])
    expect(waits('SOURCE_APPROVED')).toEqual([false, true])
    expect(waits('EXECUTED')).toEqual([false, false])
  })

  it('names what both ceilings become', () => {
    expect(ceilingsAfter(move)).toEqual({ source: { before: 1_000_000, after: 900_000 }, target: { before: 1_000_000, after: 1_100_000 } })
  })

  it('refuses what is reserved, and an override that would grow too large for what is left', () => {
    expect(moveProblem(move)).toBeNull()
    expect(moveProblem({ ...move, amount: Number.NaN })).toMatch(/above zero/)
    expect(moveProblem({ ...move, source: line({ encumbered_minor: 900_001 }) })).toMatch(/uncommitted/)
    expect(moveProblem({ ...move, source: line({ variance_override_minor: 150_000 }), amount: 1 })).toMatch(/15%/)
  })
})

describe('what a form checks first', () => {
  it('gives each seat its own steps', () => {
    expect(powersOf('treasurer')).toEqual({ keeps: true, approves: false, chairs: false })
    expect(powersOf('approver')).toEqual({ keeps: false, approves: true, chairs: false })
    expect(powersOf('chair')).toEqual({ keeps: false, approves: true, chairs: true })
    expect(powersOf(null)).toEqual({ keeps: false, approves: false, chairs: false })
  })

  it('names a safeguarding case only inside a safeguarding committee', () => {
    expect(sourcesFor(false)).not.toContain('SAFEGUARDING_CASE')
    expect(sourcesFor(true)).toContain('SAFEGUARDING_CASE')
  })

  it('offers no allocation, which could not be named here for its payment to find', () => {
    for (const isSafeguarding of [true, false]) expect(sourcesFor(isSafeguarding)).not.toContain('MISSION_ALLOCATION')
  })

  it('says which line is wrong', () => {
    const good = { category: 'TRAVEL', description: 'Buses', amount_minor: 100, is_admin_overhead: false } as const
    expect(budgetLinesProblem([good])).toBeNull()
    expect(budgetLinesProblem([good, { ...good, description: ' ' }])).toBe('Line 2: describe what it is for.')
    expect(budgetLinesProblem([{ ...good, amount_minor: typedMinor('abc') }])).toBe('Line 1: enter an amount above zero.')
  })

  it('needs dates in order, and what the budget is for where its level asks', () => {
    const terms = { title: 'Year', starts_on: '2027-01-01', ends_on: '2027-12-31', minor_virement_max_minor: 0, parent_id: null, subject_id: null }
    expect(budgetTermsProblem(terms, false)).toBeNull()
    expect(budgetTermsProblem(terms, true)).toMatch(/what this budget is for/)
    expect(budgetTermsProblem({ ...terms, ends_on: '2026-12-31' }, false)).toMatch(/ends before/)
  })

  it('refuses more than is left', () => {
    expect(amountUpTo(100, 100, 'Too much')).toBeNull()
    expect(amountUpTo(101, 100, 'Too much')).toBe('Too much')
    expect(amountUpTo(Number.NaN, 100, 'Too much')).toMatch(/above zero/)
  })

  it('puts the conditions on a pool in words, and refuses a restriction that restricts nothing', () => {
    expect(restrictionText({ ...NO_RESTRICTION, kind: 'BOARD_DESIGNATED', allowed_categories: ['MEALS'], max_admin_overhead_bps: 1_250 })).toBe(
      'Set aside by the board, for meals only, at most 12.5% for running costs',
    )
    expect(restrictionProblem(NO_RESTRICTION)).toBeNull()
    expect(restrictionProblem({ ...NO_RESTRICTION, kind: 'DONOR_RESTRICTED_PURPOSE' })).toMatch(/Name the committees/)
    expect(restrictionProblem({ ...NO_RESTRICTION, kind: 'DONOR_RESTRICTED_TIME' })).toMatch(/dates/)
    expect(restrictionProblem({ ...NO_RESTRICTION, kind: 'BOARD_DESIGNATED', max_admin_overhead_bps: Number.NaN })).toMatch(/between 0% and 100%/)
  })
})
