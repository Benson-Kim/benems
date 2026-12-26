import { describe, expect, it } from 'vitest'
import type { AssignmentInput, MissionInput, SchoolCountInput } from '../api/types'
import { assignmentProblem, missionProblem, newVisitProblem, purposeProblem, schoolCountProblem, sessionProblem, shiftProblem, yearOfCode } from './validation'

const trip: MissionInput = {
  title: 'Trip',
  occurrence_code: 'MT-2028',
  cycle_label: '2028 cycle',
  cycle_year: 2028,
  owner_id: null,
  us_liaison_id: null,
  kenya_coordinator_id: null,
  starts_on: '2028-07-03',
  ends_on: '2028-07-14',
  venue: '',
}

describe('a mission trip', () => {
  it.each<[Partial<MissionInput>, RegExp]>([
    [{ title: ' ' }, /title/],
    [{ occurrence_code: 'mt2028' }, /occurrence code/],
    [{ cycle_year: 2029 }, /must name the year/],
    [{ starts_on: '2027-12-30' }, /must fall in 2028/],
    [{ ends_on: '2028-07-01' }, /cannot be before/],
    [{ starts_on: null }, /before the departure date/],
  ])('is refused for %o', (change, message) => expect(missionProblem({ ...trip, ...change })).toMatch(message))

  it('is fine without dates', () => expect(missionProblem({ ...trip, starts_on: null, ends_on: null })).toBeNull())
  it('takes its year from its code', () => expect([yearOfCode('MT-2028-B'), yearOfCode('MT-28')]).toEqual([2028, null]))
})

describe('students', () => {
  const count: SchoolCountInput = { school_id: 'school-1', planned_count: 40, custodian_id: null, roster_reference: 'RST-28-KB' }
  it.each(['Kamau Njoroge', 'RST-28-KAMAUNJ', 'rst-28-kb', 'RST-28'])('are never named in the reference: %s', (roster_reference) =>
    expect(schoolCountProblem({ ...count, roster_reference })).toMatch(/never a name/),
  )
  it('are whole numbers up to a limit', () => {
    expect(schoolCountProblem(count)).toBeNull()
    expect(schoolCountProblem({ ...count, planned_count: 5001 })).toMatch(/0 to 5000/)
    expect(newVisitProblem({ school_id: 's', title: '', contact_member_id: null, visit_date: null, local_time: null, venue: '', planned_count: 1.5 })).toMatch(/whole number/)
  })
})

describe('a volunteer booking', () => {
  const booking: AssignmentInput = {
    member_id: 'member-1',
    role: 'DRIVER',
    exclusive: true,
    day_id: null,
    session_id: null,
    starts_at: '2028-07-08T06:00:00Z',
    ends_at: '2028-07-08T07:00:00Z',
    buffer_before: 30,
    buffer_after: 30,
  }
  it('takes its times from the session, or needs them', () => {
    expect(assignmentProblem(booking)).toBeNull()
    expect(assignmentProblem({ ...booking, starts_at: null })).toMatch(/when/)
    expect(assignmentProblem({ ...booking, session_id: 's', starts_at: null, ends_at: null })).toBeNull()
    expect(assignmentProblem({ ...booking, ends_at: booking.starts_at })).toMatch(/end after/)
    expect(assignmentProblem({ ...booking, buffer_after: 241 })).toMatch(/240/)
  })
})

describe('the rest', () => {
  it('checks sessions, moves and purposes', () => {
    const session = { title: 'Opening', objective: '', start_time: '09:00', end_time: null, owner_id: null }
    expect(sessionProblem(session)).toMatch(/both/)
    expect(sessionProblem({ ...session, end_time: '10:00' })).toBeNull()
    expect([shiftProblem(0), shiftProblem(366), shiftProblem(null)].every(Boolean)).toBe(true)
    expect(shiftProblem(-365)).toBeNull()
    expect(purposeProblem('too short')).toMatch(/at least 10/)
    expect(purposeProblem('Printed for the drivers')).toBeNull()
  })
})
