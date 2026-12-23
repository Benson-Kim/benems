import { describe, expect, it } from 'vitest'
import { UserFacingError } from './errors'
import { ConflictError } from './mockStore'
import {
  applicationSaveError,
  changeProblem,
  maxChangeNote,
  maxCourse,
  newApplicationProblem,
  openCyclesFor,
  upsertPortalApplication,
  type PortalApplication,
} from './myScholarships'

const sampleApp = (overrides: Partial<PortalApplication> = {}): PortalApplication => ({
  id: 'APP-25-007',
  version: 1,
  cycle: 'PSS 2025',
  course: 'BSc Agriculture, Egerton University',
  sentOn: null,
  status: { label: 'Draft, not sent yet', tone: 'bg-surface-muted text-ink-soft' },
  withGraduate: true,
  award: null,
  ...overrides,
})

describe('openCyclesFor', () => {
  it('returns open cycles not yet applied to and excludes closed cycles', () => {
    expect(openCyclesFor([])).toEqual(['PSS 2025'])
    expect(openCyclesFor([{ cycle: 'PSS 2024' }])).toEqual(['PSS 2025'])
    expect(openCyclesFor([{ cycle: 'PSS 2025' }])).toEqual([])
  })
})

describe('upsertPortalApplication', () => {
  it('inserts new applications in newest-cycle-first order and replaces existing ones by id', () => {
    const older = sampleApp({ id: 'APP-24-011', cycle: 'PSS 2024', version: 1 })
    const newer = sampleApp({ id: 'APP-25-007', cycle: 'PSS 2025', version: 1 })
    const inserted = upsertPortalApplication([older], newer)
    expect(inserted.map((a) => a.id)).toEqual(['APP-25-007', 'APP-24-011'])

    const revised = sampleApp({ id: 'APP-25-007', cycle: 'PSS 2025', version: 2, course: 'BSc Nursing, Moi University' })
    const updated = upsertPortalApplication(inserted, revised)
    expect(updated).toHaveLength(2)
    expect(updated[0].version).toBe(2)
    expect(updated[0].course).toBe('BSc Nursing, Moi University')

    expect(upsertPortalApplication(undefined, newer)).toEqual([newer])
  })
})

describe('newApplicationProblem', () => {
  it('validates cycle and course length/presence', () => {
    expect(newApplicationProblem({ cycle: '', course: 'BSc Nursing' })).toBe('Choose the scholarship cycle you are applying to.')
    expect(newApplicationProblem({ cycle: 'PSS 2025', course: '   ' })).toBe('Enter the course and the college or university.')
    expect(newApplicationProblem({ cycle: 'PSS 2025', course: 'a'.repeat(maxCourse + 1) })).toBe(`Keep the course under ${maxCourse} characters.`)
    expect(newApplicationProblem({ cycle: 'PSS 2025', course: '  BSc Nursing, Moi University  ' })).toBeNull()
  })
})

describe('changeProblem', () => {
  it('validates note and course length/presence', () => {
    expect(changeProblem({ course: 'BSc Nursing', note: '   ' })).toBe('Say briefly what you changed, so the reviewers can see it.')
    expect(changeProblem({ course: 'BSc Nursing', note: 'x'.repeat(maxChangeNote + 1) })).toBe(`Keep the note under ${maxChangeNote} characters.`)
    expect(changeProblem({ course: '   ', note: 'Updated college name' })).toBe('Enter the course and the college or university.')
    expect(changeProblem({ course: 'BSc Nursing, Moi University', note: 'Corrected campus name' })).toBeNull()
  })
})

describe('applicationSaveError', () => {
  it('maps ConflictError, non-blank UserFacingError, blank UserFacingError, and unknown errors', () => {
    expect(applicationSaveError(new ConflictError(null))).toBe(
      'This application changed while you had it open, so nothing was saved. Close it and open it again.',
    )
    expect(applicationSaveError(new UserFacingError('  Already submitted.  '))).toBe('Already submitted.')
    expect(applicationSaveError(new UserFacingError('   '))).toBe('Your application could not be saved. Try again.')
    expect(applicationSaveError(new Error('Network down'))).toBe('Your application could not be saved. Try again.')
  })
})
