import { describe, expect, it } from 'vitest'
import { aBooking, aDay, aMission, anEvent, anItem, aPack } from '../testRecords'
import { canArchive, canChange, canRecord, confirmBooking, confirmDayState, confirmDecision, confirmArchive, confirmPhase, hrefOf, isShort, packState, scheduleValue } from './viewModels'

describe('what can be done with an event', () => {
  it('follows its phase and whether it is archived', () => {
    expect(canChange(anEvent())).toBe(true)
    expect(canChange(anEvent({ phase: 'COMPLETED' }))).toBe(false)
    expect(canChange(anEvent({ can_edit: false }))).toBe(false)
    expect(canRecord(anEvent({ phase: 'COMPLETED' }))).toBe(true)
    expect(canRecord(anEvent({ phase: 'CANCELLED' }))).toBe(false)
    expect(canRecord(anEvent({ archived_at: '2028-01-01T00:00:00Z' }))).toBe(false)
  })
  it('allows archiving a draft or something that is over, but never a retreat', () => {
    expect(canArchive(anEvent())).toBe(true)
    expect(canArchive(anEvent({ phase: 'CONFIRMED' }))).toBe(false)
    expect(canArchive(anEvent({ type: 'RETREAT', phase: 'CANCELLED' }))).toBe(false)
  })
})

describe('what people are told first', () => {
  it('says what a plan still lacks before somebody confirms it', () => {
    expect(confirmPhase(aMission(), 'CONFIRM', ['SESSIONS_MISSING']).consequence).toContain('A retreat day has no sessions.')
    expect(confirmPhase(aMission(), 'CANCEL', ['SESSIONS_MISSING']).consequence).not.toContain('Still missing')
  })
  it('says when a step is taken before the days it belongs to', () => {
    const trip = aMission({ starts_on: '2028-07-20', ends_on: '2028-07-27' })
    expect(confirmPhase(trip, 'START', [], '2028-01-10').consequence).toContain('It is early: this begins on 20 Jul 2028.')
    expect(confirmPhase(trip, 'START', [], '2028-07-20').consequence).not.toContain('early')
    expect(confirmPhase(trip, 'COMPLETE', [], '2028-07-26').consequence).toContain('the last day is 27 Jul 2028.')
    expect(confirmPhase(trip, 'CANCEL', [], '2028-01-10').consequence).not.toContain('early')
  })
  it('says that finishing a trip leaves its parts alone, and that calling it off frees its volunteers', () => {
    expect(confirmPhase(aMission(), 'COMPLETE')).toMatchObject({ permanent: true, consequence: expect.stringContaining('keep their own phases') as string })
    expect(confirmPhase(aMission(), 'CANCEL').consequence).toContain('released')
  })

  it('says on archiving that whoever served at finished work stays on record', () => {
    const visit = aMission({ type: 'SCHOOL_VISIT' })
    expect(confirmArchive(visit).consequence).toContain('Volunteers booked for it are released')
    expect(confirmArchive({ ...visit, phase: 'COMPLETED' }).consequence).not.toContain('released')
    expect(confirmArchive(aMission({ phase: 'COMPLETED' })).consequence).toContain('never took place')
  })
  it('says who is booked, for how long, and whether they can be booked elsewhere', () => {
    expect(confirmBooking(aBooking()).consequence).toMatch(/cannot be booked anywhere else.*30 minutes before and 15 minutes after/)
    expect(confirmBooking(aBooking({ exclusive: false })).consequence).toContain('can take on other work')
  })
  it('names the revision a decision is about', () => {
    expect(confirmDecision(aMission(), 'SAFEGUARDING', 'APPROVED')).toMatchObject({
      title: 'Approve revision 4: safeguarding?',
      consequence: expect.stringContaining('never be edited') as string,
    })
  })
  it('marks the steps of a day that cannot be undone', () => {
    expect(confirmDayState(aDay(), 'COMPLETED').permanent).toBe(true)
    expect(confirmDayState(aDay(), 'IN_PROGRESS').permanent).toBe(false)
  })
})

describe('how records read', () => {
  it('links a trip to its own page and everything else to the event page', () => {
    expect(hrefOf(aMission())).toBe('/missions/mission-1')
    expect(hrefOf(anEvent({ type: 'SCHOOL_VISIT' }))).toBe('/events/event-1')
  })
  it('tells an open pack from a withdrawn and an expired one', () => {
    const closed = { is_open: false }
    expect([packState(aPack()), packState(aPack({ ...closed, revoked_at: '2028-06-01T09:00:00Z' })), packState(aPack(closed))].map((state) => state.label)).toEqual(['Open', 'Withdrawn', 'Expired'])
  })
  it('flags what has not been secured in full', () => {
    expect(isShort(anItem())).toBe(true)
    expect(isShort(anItem({ confirmed_quantity: 2 }))).toBe(false)
    expect(isShort(anItem({ state: 'CANCELLED' }))).toBe(false)
    expect(isShort(anItem({ required_quantity: null }))).toBe(false)
  })
  it('puts recorded values in words', () => {
    const change = { id: 'c', programme_revision: 2, subject_kind: 'EVENT' as const, subject_id: 'x', from_value: '', to_value: '', changed_by_id: null, changed_at: '' }
    expect(scheduleValue({ ...change, field: 'STARTS_ON' }, '2028-07-03')).toBe('03 Jul 2028')
    expect(scheduleValue({ ...change, field: 'PHASE' }, 'IN_PROGRESS')).toBe('In progress')
    expect(scheduleValue({ ...change, field: 'START_TIME' }, '09:00:00')).toBe('09:00')
    expect(scheduleValue({ ...change, field: 'ENDS_ON' }, '')).toBeNull()
  })
})
