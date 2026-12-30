import { describe, expect, it } from 'vitest'
import { birthYearProblem, bornOf, bornProblem, isSameBirth, noBirth } from './born'

describe('a birth date that is typed', () => {
  it('leaves what is recorded alone when nothing is filled in', () => {
    expect(bornOf(noBirth)).toBeUndefined()
    expect(bornProblem(noBirth)).toBeNull()
  })

  it('counts as the whole date, whatever year stood there before', () => {
    expect(bornOf({ ...noBirth, date: '2005-03-14', year: '1999' })).toEqual({ date: '2005-03-14', year: null })
  })

  it('is held back while the date in the box cannot be used', () => {
    expect(bornProblem({ ...noBirth, isHeld: true })).toBe('Check the date of birth.')
    expect(bornProblem({ ...noBirth, date: '1949-12-31' })).toMatch(/1950 or later/)
  })

  it.each(['05', 'soon', '1949', '3005', '20.5'])('refuses the year "%s"', (year) => {
    expect(bornProblem({ ...noBirth, year })).toMatch(/^Enter the year of birth/)
  })

  it('takes a year from 1950 to this one', () => {
    expect([1949, 1950, 2026, 2027].map((year) => birthYearProblem(year, 2026) === null)).toEqual([false, true, true, false])
  })

  it('is the same only with the same date and year', () => {
    expect(isSameBirth({ date: null, year: 2004 }, { date: null, year: 2004 })).toBe(true)
    expect(isSameBirth({ date: null, year: 2004 }, undefined)).toBe(false)
  })
})
