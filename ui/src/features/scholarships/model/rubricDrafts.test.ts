import { describe, expect, it } from 'vitest'
import { aParameter, someFacts, someRules } from '../testRules'
import { COUNTIES } from '@/lib/counties'
import { amendmentProblem, asGroup, assessmentProblem, blankParameter, blankRules, conditionOf, rulesProblem, settledRules, weightOf } from './rubricDrafts'
import { readRubric } from './rubricPreview'
import type { GateNode } from './rubricTypes'
import { factLabel, plainLabel, numberOf, percent, reasonName, valueName } from './rubricWords'
import { shortlistNotice, whyNotOpen } from './viewModels'

const files = import.meta.glob<{ counties: string[] }>('../../../../../spec/test-vectors/scholarship-rubric-v1.json', { import: 'default', eager: true })
const factOf = (key: string) => {
  const spec = someFacts.find((one) => one.key === key)
  if (!spec) throw new Error(`${key} is not listed`)
  return spec
}

describe('rules being written', () => {
  it('start with one condition and need a criterion', () => {
    expect(rulesProblem(blankRules(someFacts), someFacts)).toMatch(/at least one criterion/)
  })

  it('can gain a condition when they began as a single one', () => {
    const { gates } = someRules()
    expect(asGroup(gates)).toBe(gates)
    expect(asGroup({ op: 'exists', fact: 'beneficiary.status' })).toEqual({ op: 'and', args: [{ op: 'exists', fact: 'beneficiary.status' }] })
  })

  it('are complete with the first criterion somebody adds', () => {
    const rules = { ...blankRules(someFacts), parameters: [blankParameter(factOf('beneficiary.status'), [])] }
    expect(rulesProblem(rules, someFacts)).toBeNull()
  })

  it('give a new criterion the weight that is left and an id of its own', () => {
    const first = aParameter({ param_id: 'criterion_2', weight_bps: 7000 })
    const next = blankParameter(factOf('beneficiary.is_minor'), [first])
    expect([next.param_id, next.weight_bps]).toEqual(['criterion_3', 3000])
    expect(weightOf([first, next])).toBe(10_000)
    expect(blankParameter(factOf('beneficiary.is_minor'), [first, next]).weight_bps).toBeNull()
  })

  it.each([4_999, 5_001])('are refused when the weights make 5000 and %i', (weight_bps) => {
    const parameters = [aParameter({ weight_bps: 5_000 }), aParameter({ param_id: 'second', weight_bps })]
    expect(rulesProblem(someRules({ parameters }), someFacts)).toMatch(/exactly 100%/)
  })

  it('name the criterion that is at fault', () => {
    const parameters = [aParameter({ weight_bps: 5000 }), aParameter({ param_id: 'second', label: 'Attendance', weight_bps: null })]
    expect(rulesProblem(someRules({ parameters }), someFacts)).toBe('Attendance: Give a percentage from 0.01 to 100, with at most two decimals.')
    expect(rulesProblem(someRules({ gates: { op: 'gte', fact: 'documents.required_count_verified', value: null } }), someFacts)).toMatch(/^Who is eligible: /)
  })

  it('speak of points and of facts in hundredths as people write them', () => {
    const mean = { ...factOf('documents.required_count_verified'), key: 'education.latest_term_mean_points_x100', label: 'Latest term mean points, times 100', minimum: 0, maximum: 1200 }
    const problemOf = (bands: { from: number | null; points_bps: number | null }[], fact = mean.key) =>
      rulesProblem(someRules({ parameters: [aParameter({ label: 'Marks', fact, scorer: { kind: 'band_table', bands } as never })] }), [...someFacts, mean])
    expect(problemOf([{ from: 0, points_bps: null }])).toBe('Marks: Give a percentage from 0 to 100, with at most two decimals.')
    expect(problemOf([{ from: null, points_bps: 0 }])).toBe('Marks: Give a number from 0 to 12, with at most two decimals.')
    expect(rulesProblem(someRules({ parameters: [aParameter({ label: 'Marks', fact: mean.key, scorer: { kind: 'boolean_points', true_bps: 0, false_bps: 0 } })] }), [...someFacts, mean])).toBe(
      'Marks: Latest term mean points cannot be scored this way.',
    )
  })

  it('ask why a missing fact earns nothing, and forget the reason with another choice', () => {
    const unfair = aParameter({ missing_policy: 'ZERO_POINTS', missing_justification: 'short' })
    expect(rulesProblem(someRules({ parameters: [unfair] }), someFacts)).toMatch(/at least 10 characters/)
    const changed = someRules({ parameters: [{ ...unfair, missing_policy: 'REQUIRE_VERIFICATION' }] })
    expect(settledRules(changed).parameters[0]).not.toHaveProperty('missing_justification')
    expect(rulesProblem(changed, someFacts)).toBeNull()
  })
})

describe('a condition', () => {
  const status = factOf('beneficiary.status')
  it('keeps its value while the comparison changes, and drops it with another fact', () => {
    const one = conditionOf(status, 'eq', { op: 'eq', fact: status.key, value: 'Inactive' })
    const several = conditionOf(status, 'in', one)
    expect(several).toEqual({ op: 'in', fact: status.key, values: ['Inactive'] })
    expect(conditionOf(status, 'neq', several)).toEqual({ op: 'neq', fact: status.key, value: 'Inactive' })
    expect(conditionOf(factOf('documents.required_count_verified'), 'in', several)).toEqual({ op: 'gte', fact: 'documents.required_count_verified', value: null })
  })

  it('is refused seven deep and accepted six deep', () => {
    const nest = (depth: number): GateNode => (depth === 1 ? { op: 'exists', fact: status.key } : { op: 'not', arg: nest(depth - 1) })
    const read = (depth: number) => () => readRubric(nest(depth), someRules().parameters, someFacts)
    expect(read(6)).not.toThrow()
    expect(read(7)).toThrow(/at most 6 deep/)
  })
})

describe('an amendment', () => {
  it('needs an assessment and the board’s reason', () => {
    expect(amendmentProblem(someRules(), someFacts, '', 'The board agreed')).toMatch(/assessment/)
    expect(amendmentProblem(someRules(), someFacts, 'DPIA-2026-01', '')).toMatch(/reason/)
    expect(amendmentProblem(someRules(), someFacts, 'DPIA-2026-01', 'The board agreed')).toBeNull()
    expect(assessmentProblem('', false)).toBeNull()
    expect(assessmentProblem('no spaces', false)).toMatch(/3 to 64/)
  })
})

describe('words', () => {
  it('show basis points exactly', () => {
    expect([0, 5, 50, 8250, 3333, 10_000].map(percent)).toEqual(['0%', '0.05%', '0.5%', '82.5%', '33.33%', '100%'])
  })

  it('show a fact kept in hundredths as people read it', () => {
    const mean = { ...factOf('documents.required_count_verified'), key: 'education.latest_term_mean_points_x100', label: 'Latest term mean points, times 100' }
    expect(factLabel(mean)).toBe('Latest term mean points')
    expect(['Attendance percentage, times 100', 'Attendance'].map(plainLabel)).toEqual(['Attendance percentage', 'Attendance'])
    expect([850, 1200, 1005].map((value) => numberOf(mean, value))).toEqual(['8.5', '12', '10.05'])
    expect(valueName(mean, 850)).toBe('8.5')
    expect(numberOf(factOf('documents.required_count_verified'), 12)).toBe('12')
  })

  it('name reasons and values', () => {
    expect(reasonName('beneficiary.status:NOT_MET', someFacts)).toBe('Record status: not met')
    expect(reasonName('documents.required_count_verified:MISSING', someFacts)).toBe('Required documents verified: not known yet')
    expect(valueName({ ...factOf('beneficiary.status'), key: 'beneficiary.county_code' }, '047')).toBe('Nairobi')
  })

  it('list counties in the order of the server’s codes', () => {
    expect(Object.values(files)[0].counties).toEqual([...COUNTIES])
  })
})

describe('who may open a cycle', () => {
  const draft = { is_mine: false, can_open: true, dpia_reference_code: 'DPIA-2026-01' }
  const calm = { hasEdits: false, hasConflict: false }
  it('is someone who wrote none of the rules', () => {
    expect(whyNotOpen(draft, calm)).toBeNull()
    expect(whyNotOpen({ ...draft, is_mine: true, can_open: false }, calm)).toMatch(/someone else has to open/)
    expect(whyNotOpen(draft, { ...calm, hasEdits: true })).toMatch(/someone else has to open/)
    expect(whyNotOpen({ ...draft, dpia_reference_code: '', can_open: false }, calm)).toMatch(/assessment/)
    expect(whyNotOpen(draft, { ...calm, hasConflict: true })).toMatch(/conflict of interest/)
    expect(whyNotOpen(null, calm)).toMatch(/Save the rules first/)
  })
})

describe('a shortlist says what it leaves out', () => {
  const page = { ranks_shown: true, awaiting_my_review: 0, score_visibility_policy: 'blind_until_recommendation_submitted' as const }
  it('only when it does', () => {
    expect(shortlistNotice(page)).toEqual([])
    expect(shortlistNotice({ ...page, awaiting_my_review: 2, ranks_shown: false })).toEqual([expect.stringMatching(/^2 applications are waiting/), expect.stringMatching(/^Places are left out/)])
    expect(shortlistNotice({ ...page, score_visibility_policy: 'coordinator_triage_only' })).toEqual([expect.stringMatching(/only coordinators/)])
  })
})
