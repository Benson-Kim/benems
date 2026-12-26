import { describe, expect, it } from 'vitest'
import { AccessBudgetExceededError, StepUpRequiredError, UserFacingError } from '@/lib/errors'
import { ConflictError, NotFoundError } from '@/lib/storeTypes'
import { CYCLE_WORDS, failureOf, isNoLongerOpen } from './errors'
import { queryOf, withFilters } from './filters'
import {
  amountToMinor,
  awardFormProblem,
  awardTermsOf,
  changedTerms,
  changeProblem,
  checklistKeysOf,
  courseProblem,
  cycleProblem,
  evidenceProblem,
  longTextProblem,
  MAX_COURSE,
  MAX_EVIDENCE,
  MAX_LONG_TEXT,
  MAX_REASON,
  newApplicationProblem,
  portalChangeOf,
  reasonProblem,
  searchText,
  type AwardForm,
} from './validation'

const HIDDEN = String.fromCharCode(0x202e)

describe('text the server would refuse', () => {
  it('holds reasons to 3 to 500 characters once trimmed', () => {
    expect(reasonProblem('  ')).toBe('Enter the reason.')
    expect(reasonProblem(' ab ')).toMatch(/Say a little more/)
    expect(reasonProblem('abc')).toBeNull()
    expect(reasonProblem('x'.repeat(MAX_REASON))).toBeNull()
    expect(reasonProblem('x'.repeat(MAX_REASON + 1))).toMatch(/500 characters/)
  })

  it('holds the longer fields to their own limits', () => {
    expect(longTextProblem('x'.repeat(MAX_LONG_TEXT), 'your reasons')).toBeNull()
    expect(longTextProblem('x'.repeat(MAX_LONG_TEXT + 1), 'your reasons')).toMatch(/your reasons to 2000/)
    expect(courseProblem('x'.repeat(MAX_COURSE + 1))).toMatch(/160/)
    expect(evidenceProblem('x'.repeat(MAX_EVIDENCE + 1))).toMatch(/128/)
    expect(evidenceProblem('')).toBeNull()
  })

  it('refuses hidden characters that could disguise what was written', () => {
    expect(reasonProblem(`good${HIDDEN}reason`)).toMatch(/hidden/)
    expect(courseProblem(`BSc${HIDDEN} Nursing`)).toMatch(/hidden/)
    expect(searchText(`Am${HIDDEN}ani`)).toBe('Amani')
  })
})

describe('an application', () => {
  it('needs a cycle, then a course', () => {
    expect(newApplicationProblem({ cycleId: '', course: 'BSc' })).toMatch(/Choose the scholarship cycle/)
    expect(newApplicationProblem({ cycleId: 'c', course: ' ' })).toMatch(/Enter the course/)
    expect(newApplicationProblem({ cycleId: 'c', course: 'BSc Nursing' })).toBeNull()
  })

  it('needs a note with every change', () => {
    expect(changeProblem({ course: 'BSc', note: ' ' })).toMatch(/what you changed/)
    expect(changeProblem({ course: 'BSc', note: 'New campus' })).toBeNull()
  })
})

describe('a cycle', () => {
  const cycle = { label: 'PSS 2026', opens_on: '2026-02-01', closes_on: '2026-05-31', min_required_reviews: 2, score_visibility_policy: 'blind_until_recommendation_submitted' as const, required_checklist_keys: ['fee_statement'] }

  it('accepts one to ten recommendations', () => {
    for (const [count, isFine] of [[0, false], [1, true], [10, true], [11, false], [1.5, false], [Number.NaN, false]] as const) {
      expect(cycleProblem({ ...cycle, min_required_reviews: count }) === null).toBe(isFine)
    }
  })

  it('cannot close before it opens, and can last one day', () => {
    expect(cycleProblem({ ...cycle, closes_on: '2026-01-31' })).toMatch(/close before it opens/)
    expect(cycleProblem({ ...cycle, closes_on: '2026-02-01' })).toBeNull()
  })

  it('turns checklist lines into keys and refuses repeats', () => {
    expect(checklistKeysOf('Fee statement\n\n Admission letter ')).toEqual(['fee_statement', 'admission_letter'])
    expect(cycleProblem({ ...cycle, required_checklist_keys: ['a', 'a'] })).toMatch(/once/)
    expect(cycleProblem({ ...cycle, required_checklist_keys: ['1st_item'] })).toMatch(/Start each/)
  })
})

describe('award terms', () => {
  const form: AwardForm = { startsOn: '2026-09-01', endsOn: '2027-08-31', currency: 'KES', amount: '45,000.50', conditions: ' Keep passing. ' }

  it('counts money in whole smallest units', () => {
    expect(amountToMinor('45,000.50')).toBe(4_500_050)
    expect(amountToMinor('0.1')).toBe(10)
    expect(amountToMinor('1.005')).toBeNull()
    expect(amountToMinor('-5')).toBeNull()
  })

  it('refuses a zero amount and an end before the start', () => {
    expect(awardFormProblem({ ...form, amount: '0' })).toMatch(/above zero/)
    expect(awardFormProblem({ ...form, endsOn: '2026-08-31' })).toMatch(/end before it starts/)
    expect(awardFormProblem(form)).toBeNull()
  })

  it('sends only what changed, with amount and currency together', () => {
    const terms = awardTermsOf(form)
    expect(changedTerms(terms, terms)).toEqual({})
    expect(changedTerms(terms, { ...terms, currency: 'USD' })).toEqual({ amount_minor: 4_500_050, currency: 'USD' })
    expect(changedTerms(terms, awardTermsOf({ ...form, amount: '' }))).toEqual({ amount_minor: null, currency: null })
  })
})

describe('filters in the link', () => {
  it('reads what it knows and ignores the rest', () => {
    expect(queryOf(new URLSearchParams('search=amani&state=SUBMITTED&cycle=c-1&sort=reference_code'))).toEqual({
      search: 'amani',
      state: 'SUBMITTED',
      cycleId: 'c-1',
      sort: 'reference_code',
    })
    expect(queryOf(new URLSearchParams('state=toString&cycle=../x&sort=salary'))).toEqual({ search: '', state: '', cycleId: '', sort: '-created_at' })
  })

  it('leaves defaults out and keeps other parts of the link', () => {
    const next = withFilters(new URLSearchParams('tab=x&state=SUBMITTED'), { state: '', search: 'ama' })
    expect(next.toString()).toBe('tab=x&search=ama')
  })
})

describe('what a refusal means', () => {
  it('sorts refusals into what the person can do about them', () => {
    expect(failureOf(new ConflictError(null), 'x').kind).toBe('stale')
    expect(failureOf(new UserFacingError('', { code: 'precondition_required' }), 'x').kind).toBe('stale')
    expect(failureOf(new NotFoundError('gone'), 'x').kind).toBe('closed')
    expect(failureOf(new StepUpRequiredError(), 'x').kind).toBe('step-up')
    expect(failureOf(new AccessBudgetExceededError('hour', 50), 'x').kind).toBe('busy')
    expect(failureOf(new UserFacingError('slow', { code: 'rate_limited' }), 'x').kind).toBe('busy')
    expect(failureOf(new UserFacingError('A rule.', { code: 'duplicate_award' }), 'x')).toEqual({ kind: 'rule', message: 'A rule.' })
    expect(failureOf(new TypeError('socket detail'), 'Try again.')).toEqual({ kind: 'unknown', message: 'Try again.' })
  })

  it('names the record the page is about', () => {
    expect(failureOf(new ConflictError(null), 'x', CYCLE_WORDS).message).toMatch(/^This cycle changed/)
  })
})

describe('a graduate’s change', () => {
  it('sends a new course, or marks a note on its own as something reviewers must read', () => {
    expect(portalChangeOf('BSc Nursing', { course: ' BSc Physics ', note: ' New offer ' })).toEqual({ summary: 'New offer', course_label: 'BSc Physics' })
    expect(portalChangeOf('BSc Nursing', { course: 'BSc Nursing ', note: 'Here is my fee statement' })).toEqual({ summary: 'Here is my fee statement', is_material: true })
  })
})

describe('a record that is no longer open', () => {
  it('is told apart from one that could not be loaded', () => {
    expect(isNoLongerOpen(new NotFoundError())).toBe(true)
    expect(isNoLongerOpen(new UserFacingError('Not yours.', { code: 'permission_denied' }))).toBe(true)
    expect(isNoLongerOpen(new UserFacingError('Request failed (503).', { retryable: true }))).toBe(false)
    expect(isNoLongerOpen(null)).toBe(false)
  })
})
