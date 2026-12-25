import { describe, expect, it } from 'vitest'
import { aDay, aMission, anEvent, aSession } from '../testRecords'
import { confirmReschedule, isSameSchedule, momentOf, movesOf, movesProblem, partsOf, withTimes, type SchedulePart } from './schedule'

const days = [aDay(1), aDay(2), aDay(3)]
const visit = anEvent({ id: 'visit-1', type: 'SCHOOL_VISIT', title: 'Kaaga Boys', starts_on: '2028-07-05', ends_on: '2028-07-05' })
const parts = partsOf(aMission(), [visit], days, [aSession()])
const part = (id: string) => parts.find((one) => one.id === id) as SchedulePart

describe('the parts that can move', () => {
  it('leave out the retreat, what is over or under way, and cancelled sessions', () => {
    const events = [visit, anEvent({ id: 'retreat-1', type: 'RETREAT' }), anEvent({ id: 'done', phase: 'COMPLETED' }), anEvent({ id: 'running', phase: 'IN_PROGRESS' })]
    const listed = partsOf(aMission(), events, [aDay(1), aDay(2, { state: 'IN_PROGRESS' })], [aSession(), aSession({ id: 'off', state: 'CANCELLED' })])
    expect(listed.map((one) => one.id)).toEqual(['mission-1', 'visit-1', 'day-1', 'session-1'])
  })
})

describe('single moves', () => {
  it('send only what changed, with the version the person saw', () => {
    const draft = withTimes(parts, withTimes(parts, {}, part('visit-1'), { from: '2028-07-06' }), part('session-1'), { until: '11:00' })
    expect(movesOf(parts, draft)).toEqual([
      { kind: 'EVENT', id: 'visit-1', version: 3, starts_on: '2028-07-06' },
      { kind: 'RETREAT_SESSION', id: 'session-1', version: 5, end_time: '11:00' },
    ])
  })

  it('take the other two retreat days along with the first', () => {
    const draft = withTimes(parts, {}, part('day-1'), { from: '2028-07-30' })
    expect(movesOf(parts, draft).map((move) => 'local_date' in move && move.local_date)).toEqual(['2028-07-30', '2028-07-31', '2028-08-01'])
    expect(movesProblem(parts, draft)).toBeNull()
  })

  it('are refused when they leave the programme out of order', () => {
    expect(movesProblem(parts, {})).toMatch(/Change at least one/)
    expect(movesProblem(parts, withTimes(parts, {}, part('day-2'), { from: '2028-07-20' }))).toMatch(/follow each other/)
    expect(movesProblem(parts, withTimes(parts, {}, part('visit-1'), { until: '2028-07-01' }))).toMatch(/Kaaga Boys: the last day/)
    expect(movesProblem(parts, withTimes(parts, {}, part('session-1'), { until: '08:00' }))).toMatch(/after the start/)
    expect(movesProblem(parts, withTimes(parts, {}, part('session-1'), { until: null }))).toMatch(/both the start and the end/)
  })

  it('are compared with the programme as it was read', () => {
    expect(isSameSchedule(parts, partsOf(aMission(), [visit], days, [aSession()]))).toBe(true)
    expect(isSameSchedule(parts, partsOf(aMission(), [{ ...visit, version: 4 }], days, [aSession()]))).toBe(false)
    expect(isSameSchedule(parts, parts.slice(1))).toBe(false)
  })
})

describe('the warning before a move', () => {
  it('names the new arrival and says that approvals lapse', () => {
    const { title, consequence } = confirmReschedule(aMission(), { shift_days: -2 })
    expect(title).toBe('Move everything 2 days earlier?')
    expect(consequence).toContain('01 Jul 2028')
    expect(consequence).toContain('Earlier approvals no longer count')
  })
})

describe('a time on the organization’s clock', () => {
  it('names the same moment on every computer', () => {
    expect(momentOf('2028-07-08', '09:00')).toBe('2028-07-08T06:00:00.000Z')
    expect(momentOf('2028-07-08', '01:30')).toBe('2028-07-07T22:30:00.000Z')
  })
  it('is empty until both parts are given', () => {
    expect(momentOf('', '09:00')).toBeNull()
    expect(momentOf('2028-02-30', '09:00')).toBeNull()
    expect(momentOf('2028-07-08', '')).toBeNull()
  })
})
