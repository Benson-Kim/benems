import { describe, expect, it } from 'vitest'
import { canCreateTasks, canDeleteRosterMember, canManageRoster, canManageTask, taskEventsFor } from './teamAccess'
import type { Actor } from './permissions'

const EVENTS = [{ id: 'EVT-1' }, { id: 'EVT-2' }, { id: 'EVT-3' }]
const orgAdmin: Actor = { role: 'System Admin', memberId: 'TM-1', scope: [{ kind: 'ORGANIZATION' }], authenticated: true }
const eventCoordinator: Actor = { role: 'Event coordinator', memberId: 'TM-2', scope: [{ kind: 'EVENT', eventId: 'EVT-2' }], authenticated: true }
const steward: Actor = { role: 'Records steward', memberId: 'TM-3', scope: [{ kind: 'ORGANIZATION' }], authenticated: true }

describe('team access', () => {
  it('shows roster actions only with organization scope', () => {
    expect(canManageRoster(orgAdmin)).toBe(true)
    expect(canManageRoster(eventCoordinator)).toBe(false)
    expect(canManageRoster(steward)).toBe(false)
    expect(canDeleteRosterMember(orgAdmin)).toBe(true)
    expect(canDeleteRosterMember(eventCoordinator)).toBe(false)
  })

  it('lets an event coordinator manage tasks of their own event only', () => {
    expect(canManageTask(eventCoordinator, 'EVT-2')).toBe(true)
    expect(canManageTask(eventCoordinator, 'EVT-1')).toBe(false)
    expect(canManageTask(eventCoordinator, null)).toBe(false)
    expect(canManageTask(orgAdmin, null)).toBe(true)
  })

  it('offers the add-task button to anyone who can file at least one task', () => {
    expect(canCreateTasks(orgAdmin, EVENTS)).toBe(true)
    expect(canCreateTasks(eventCoordinator, EVENTS)).toBe(true)
    expect(canCreateTasks(eventCoordinator, [{ id: 'EVT-9' }])).toBe(false)
    expect(canCreateTasks(steward, EVENTS)).toBe(false)
  })

  it('limits the event choices to the events in scope', () => {
    expect(taskEventsFor(orgAdmin, EVENTS)).toEqual(EVENTS)
    expect(taskEventsFor(eventCoordinator, EVENTS)).toEqual([{ id: 'EVT-2' }])
  })

  it('fails closed for a lapsed grant or a signed-out session', () => {
    expect(canManageRoster({ ...orgAdmin, grantExpiresAt: '2020-01-01T00:00:00Z' })).toBe(false)
    expect(canManageTask({ ...eventCoordinator, authenticated: false }, 'EVT-2')).toBe(false)
  })
})
