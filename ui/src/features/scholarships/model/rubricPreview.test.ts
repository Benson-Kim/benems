import { describe, expect, it } from 'vitest'
import source from './rubricPreview.ts?raw'
import { inRankOrder, policiesFor, readRubric, RubricProblem, shareOut, type Evaluation, type KnownFact, type Standing } from './rubricPreview'
import type { FactSpec } from './rubricTypes'

interface Vectors {
  facts: Record<string, Omit<FactSpec, 'key'>>
  evaluations: { name: string; gates: unknown; parameters: unknown; facts: Record<string, KnownFact>; expected: Evaluation }[]
  invalid: { name: string; gates: unknown; parameters: unknown; expected_code: string }[]
  rankings: { name: string; standings: Standing[]; expected_order: string[] }[]
}

const files = import.meta.glob<Vectors>('../../../../../spec/test-vectors/scholarship-rubric-v1.json', { import: 'default', eager: true })
const [vectors] = Object.values(files)
const catalog: FactSpec[] = Object.entries(vectors.facts).map(([key, spec]) => ({ key, ...spec }))

const problemOf = (work: () => unknown) => {
  try {
    work()
  } catch (err) {
    if (err instanceof RubricProblem) return err
    throw err
  }
  return null
}

describe('the preview gives the server’s results', () => {
  it('for enough cases', () => {
    expect(vectors.evaluations.length).toBeGreaterThanOrEqual(25)
  })

  it.each(vectors.evaluations)('$name', ({ gates, parameters, facts, expected }) => {
    expect(readRubric(gates, parameters, catalog).evaluate(new Map(Object.entries(facts)))).toEqual(expected)
  })

  it.each(vectors.invalid)('refuses $name', ({ gates, parameters, expected_code }) => {
    expect(problemOf(() => readRubric(gates, parameters, catalog))?.code).toBe(expected_code)
  })

  it.each(vectors.rankings)('ranks by $name', ({ standings, expected_order }) => {
    expect(inRankOrder(standings).map((one) => one.application_id)).toEqual(expected_order)
  })
})

describe('shared-out weights', () => {
  it('always add up to 10,000', () => {
    for (let count = 1; count <= 20; count += 1) {
      for (let step = 1; step < 40; step += 1) {
        const weights = new Map(Array.from({ length: count }, (_, index) => [`p${index}`, BigInt(1 + index * step)]))
        expect([...shareOut(weights).values()].reduce((sum, share) => sum + share, 0n)).toBe(10_000n)
      }
    }
  })
})

it('names the part of the rules that is at fault', () => {
  const [{ gates, parameters }] = vectors.evaluations
  const [first] = parameters as Record<string, unknown>[]
  expect(problemOf(() => readRubric(gates, [first, { ...first, param_id: 'second', scorer: null }], catalog))?.at).toBe('parameters[1].scorer')
})

it('counts in whole numbers and runs no text', () => {
  expect(source).not.toMatch(/\b(parseFloat|Math\.round|eval|Function)\b|\d\.\d/)
})

it('offers no way for a blank survey answer to raise a score', () => {
  const offered = (source: FactSpec['source']) => policiesFor({ ...catalog[0], source })
  expect(offered('VERIFIED')).toContain('PROPORTIONAL_RENORMALIZE')
  expect(offered('SELF_REPORTED')).toEqual(['REQUIRE_VERIFICATION', 'ZERO_POINTS'])
})
