import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { addDays, formatDate } from './dates'
import { fetchEventBudget } from './eventBudgets'
import { eventStore } from './eventStore'
import { fetchEvent, fetchEvents } from './events'
import { UserFacingError } from './errors'
import { approvalContext, approvalProblem, saveAllocation, type AllocationInput, type MissionAllocation } from './missionAllocations'
import { fetchMission, fetchMissions, phasesFor, recordSchoolDayCount, updateMission } from './missions'
import type { DutyScope } from './missionTypes'
import { archiveMessage, deleteMessage, fetchMessages, restoreMessage } from './messages'
import { can, canAccessPage, canAccessSection, evaluatePolicy, assertGrantLive, type Actor } from './permissions'
import { setViewAs, signInSession } from './session'
import { fetchTasks } from './team'
import { deleteTeamMember } from './teamMemberActions'
import { teamMemberStore } from './teamMembers'
import { transitionTask, updateTask } from './tasks'
import { updateBeneficiary } from './beneficiaryList'
import { ConflictError } from './mockStore'
import { taskStore } from './taskStore'
import { stubMemoryStorage } from './testStorage'

const org: DutyScope[] = [{ kind: 'ORGANIZATION' }]
const event = (eventId: string): DutyScope[] => [{ kind: 'EVENT', eventId }]
const as = (role: string, scope: DutyScope[]) => setViewAs({ role, scope })

beforeEach(() => {
  stubMemoryStorage()
})

afterEach(() => {
  setViewAs(null)
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('a signed-out actor is denied everything', () => {
  const signedOut: Actor = { role: 'System Admin', scope: org, memberId: 'VOL-001', authenticated: false }

  it('fails closed on sections, pages, policy and grant checks', () => {
    expect(canAccessSection(signedOut, 'Dashboard')).toBe(false)
    expect(canAccessPage(signedOut, 'Beneficiaries', '/beneficiaries')).toBe(false)
    const decision = evaluatePolicy(signedOut, 'beneficiary.edit')
    expect(decision.allowed).toBe(false)
    expect(decision.policyId).toBe('pol.beneficiary.edit.v2:unauthenticated')
    expect(() => assertGrantLive(signedOut)).toThrow(UserFacingError)
  })

  it('keeps denying on an unparseable or past grant', () => {
    const now = new Date('2026-06-01T00:00:00Z')
    const admin: Actor = { role: 'System Admin', scope: org, memberId: 'VOL-001' }
    expect(evaluatePolicy({ ...admin, grantExpiresAt: 'not a date' }, 'beneficiary.edit', { now }).allowed).toBe(false)
    expect(evaluatePolicy({ ...admin, grantExpiresAt: '2026-06-01T00:00:00Z' }, 'beneficiary.edit', { now }).allowed).toBe(false)
    expect(canAccessSection({ ...admin, grantExpiresAt: 'not a date' }, 'Dashboard')).toBe(false)
  })
})

describe('safeguarding records', () => {
  it('give System Admin no implicit access and need a grant or the focal point role', () => {
    const admin: Actor = { role: 'System Admin', scope: org, memberId: 'VOL-001' }
    const focal: Actor = { role: 'Safeguarding focal point', scope: org, memberId: 'VOL-002' }
    expect(can(admin, 'beneficiary.note', { sensitivity: 'safeguarding' })).toBe(false)
    expect(can(admin, 'beneficiary.note', { sensitivity: 'safeguarding', hasSafeguardingGrant: true })).toBe(true)
    expect(can(focal, 'beneficiary.note', { sensitivity: 'safeguarding' })).toBe(true)
  })
})

describe('team.delete', () => {
  it('is only for a System Admin with organization scope', () => {
    expect(can({ role: 'System Admin', scope: org }, 'team.delete')).toBe(true)
    expect(can({ role: 'System Admin', scope: event('MT-2027') }, 'team.delete')).toBe(false)
    expect(can({ role: 'Leadership coordinator', scope: org }, 'team.delete')).toBe(false)
    expect(can({ role: 'Access administrator', scope: org }, 'team.delete')).toBe(false)
  })

  it('refuses a permanent delete from a coordinator who can manage the team', async () => {
    as('Leadership coordinator', org)
    const member = teamMemberStore.get('TM-11')
    if (!member) throw new Error('TM-11 missing from the seed')
    await expect(deleteTeamMember(member)).rejects.toThrow(/system admin/)
  })
})

describe('ending a mission trip', () => {
  const LAST_DAY = '2027-07-31'
  const tripAt = async (daysFromTheLast: number) => {
    const trip = await fetchMission('MT-2027')
    if (!trip) throw new Error('MT-2027 missing from the seed')
    vi.useFakeTimers({ toFake: ['Date'], now: new Date(`${addDays(LAST_DAY, daysFromTheLast)}T09:00:00Z`) })
    return { end: (phase: 'COMPLETED' | 'CANCELLED') => updateMission(trip.id, trip.version, { ...trip, plannedArrival: '2027-07-10', plannedDeparture: LAST_DAY, phase }) }
  }
  afterEach(() => {
    vi.useRealTimers()
  })

  it.each(['Event coordinator', 'Retreat coordinator'])('is not for the %s', async (role) => {
    as(role, org)
    const { end } = await tripAt(0)
    for (const phase of ['COMPLETED', 'CANCELLED'] as const) await expect(end(phase)).rejects.toThrow(/complete or cancel a mission trip/)
  })

  it('is offered only to those who may do it', () => {
    const offered = (role: string) => phasesFor({ role, scope: org, memberId: 'VOL-001' }).filter((phase) => phase === 'COMPLETED' || phase === 'CANCELLED')
    expect(offered('Retreat coordinator')).toEqual([])
    expect(offered('Mission coordinator')).toEqual(['COMPLETED', 'CANCELLED'])
  })

  it.each(['Mission coordinator', 'Leadership coordinator', 'System Admin'])('is for the %s, who may complete it from its last day', async (role) => {
    as(role, org)
    const early = await tripAt(-1)
    await expect(early.end('COMPLETED')).rejects.toThrow(`This trip can be completed from ${formatDate(LAST_DAY)}, its last day.`)
    const { end } = await tripAt(0)
    // The plan of the sample trip is not ready, which is checked last
    await expect(end('COMPLETED')).rejects.toThrow(/cannot be marked Completed/)
  })
})

describe('allocations', () => {
  const input: AllocationInput = {
    recipientKind: 'NEED',
    beneficiaryId: null,
    schoolName: null,
    need: 'Sanitary pads',
    count: 40,
    supportKind: 'SUPPORT',
    description: 'Term supply',
    currency: 'KES',
    amountMinor: 500000,
  } as AllocationInput

  it('edit with allocation.edit, which event coordinators lack', async () => {
    expect(can({ role: 'Mission coordinator', scope: org }, 'allocation.edit')).toBe(true)
    expect(can({ role: 'Event coordinator', scope: org }, 'allocation.edit')).toBe(false)
    as('Event coordinator', org)
    await expect(saveAllocation('MT-2027', input)).rejects.toThrow(/mission coordinator can change an allocation/)
  })

  it('refuse a mission coordinator scoped to another event', async () => {
    as('Mission coordinator', event('EV-HAR-2027'))
    await expect(saveAllocation('MT-2027', input)).rejects.toThrow(/outside your assigned operational scope/)
  })

  it('bar everyone who drafted an allocation from approving it', () => {
    const draft = { eventId: 'MT-2027', draftedBy: ['Someone Else'], draftedByIds: ['VOL-001'], approval: null, archivedAt: null } as unknown as MissionAllocation
    expect(approvalContext(draft).disallowActorIds).toEqual(['VOL-001'])
    const approver: Actor & { name: string } = { role: 'Mission coordinator', scope: org, memberId: 'VOL-001', name: 'Renamed Person' }
    expect(approvalProblem(draft, approver)).toMatch(/drafted or changed/)
  })
})

describe('task transitions', () => {
  it('do not treat a member missing from the roster as an active participant', async () => {
    signInSession({ memberId: 'TM-09', name: 'Peter Kamau', initials: 'PK', role: 'Mentor or survey coordinator', scope: org })
    const task = taskStore.get('TK-04')
    if (!task) throw new Error('TK-04 missing from the seed')
    const realGet = teamMemberStore.get.bind(teamMemberStore)
    vi.spyOn(teamMemberStore, 'get').mockImplementation((id: string) => (id === 'TM-09' ? null : realGet(id)))
    await expect(transitionTask('TK-04', task.version, 'START', '')).rejects.toThrow(/authorized coordinators/)
  })

  it('need ORGANIZATION scope for a manager acting on a task with no event', async () => {
    as('Mission coordinator', event('MT-2027'))
    const task = taskStore.get('TK-07')
    if (!task) throw new Error('TK-07 missing from the seed')
    await expect(transitionTask('TK-07', task.version, 'BLOCK', 'Waiting')).rejects.toThrow(/outside your assigned operational scope/)
  })

  it('are listed to event-scoped staff only for their own events', async () => {
    as('Mission coordinator', event('MT-2027'))
    const page = await fetchTasks({ search: '', owner: 'all', state: 'all', page: 1, pageSize: 100 })
    expect(page.total).toBeGreaterThan(0)
    expect(page.rows.every((t) => t.event?.href.includes('MT-2027'))).toBe(true)

    as('Mission coordinator', org)
    const all = await fetchTasks({ search: '', owner: 'all', state: 'all', page: 1, pageSize: 100 })
    expect(all.total).toBeGreaterThan(page.total)
  })
})

describe('mission school counts', () => {
  const unchanged = () => {
    const trip = eventStore.get('MT-2027')
    if (!trip || !('retreat' in trip)) throw new Error('MT-2027 missing from the seed')
    const day = trip.retreat.find((d) => d.schoolCounts.length > 0)
    const count = day?.schoolCounts[0]
    const change = { dayNumber: day?.dayNumber ?? 1, schoolName: count?.schoolName ?? 'none', planned: count?.planned ?? null, actual: count?.actual ?? null }
    return { version: trip.version, change } as { version: number; change: Parameters<typeof recordSchoolDayCount>[2] }
  }

  it('check permission even when nothing changed', async () => {
    as('Records steward', org)
    const { version, change } = unchanged()
    await expect(recordSchoolDayCount('MT-2027', version, change)).rejects.toThrow(/event, mission, or retreat coordinator/)
  })

  it('check EVENT scope even when nothing changed', async () => {
    as('Mission coordinator', event('EV-HAR-2027'))
    const { version, change } = unchanged()
    await expect(recordSchoolDayCount('MT-2027', version, change)).rejects.toThrow(/outside your assigned operational scope/)
  })
})

describe('event scope on reads', () => {
  it('limits event-scoped staff to their own missions and events', async () => {
    as('Mission coordinator', event('MT-2027'))
    const missions = await fetchMissions({ search: '', phase: 'all', archived: false, page: 1, pageSize: 50 })
    expect(missions.rows.map((m) => m.id)).toEqual(['MT-2027'])
    expect(await fetchMission('MT-2027')).not.toBeNull()
    expect(await fetchEvent('EV-HAR-2027')).toBeNull()
    const events = await fetchEvents({ search: '', type: 'all', phase: 'all', page: 1, pageSize: 50 })
    expect(events.rows.every((r) => r.id === 'MT-2027')).toBe(true)
  })

  it('hides event finances from mission team members', async () => {
    as('Mission team member', event('MT-2027'))
    expect(await fetchEventBudget('MT-2027')).toEqual({ lines: [], records: [] })
    as('Mission coordinator', event('MT-2027'))
    const budget = await fetchEventBudget('MT-2027')
    expect(budget.lines.length).toBeGreaterThan(0)
    expect(budget.records.length).toBeGreaterThan(0)
    expect(await fetchEventBudget('EV-HAR-2027')).toEqual({ lines: [], records: [] })
  })
})

describe('inbox', () => {
  it('refuses archive, restore and delete from a staff member previewing a graduate inbox', async () => {
    as('System Admin', org)
    const graduateInbox = 'KH-0301'
    await expect(archiveMessage(graduateInbox, 'MSG-0001', 1)).rejects.toThrow(UserFacingError)
    await expect(restoreMessage(graduateInbox, 'MSG-0001', 1)).rejects.toThrow(UserFacingError)
    await expect(deleteMessage(graduateInbox, 'MSG-0001', 1)).rejects.toThrow(UserFacingError)
  })

  it('stops a fetch whose signal is already aborted', async () => {
    const controller = new AbortController()
    controller.abort()
    await expect(
      fetchMessages({ recipientId: 'VOL-001', view: 'inbox', page: 1, pageSize: 10 }, controller.signal),
    ).rejects.toMatchObject({ name: 'AbortError' })
  })
})

describe('a stale version on an out-of-scope record', () => {
  const school = (schoolName: string): DutyScope[] => [{ kind: 'SCHOOL', schoolName }]

  it('refuses the beneficiary update on scope instead of returning the record in a conflict', async () => {
    as('Records steward', school('Kaaga Boys'))
    const attempt = updateBeneficiary('BEN-2025-000124', 999, { name: 'Changed' })
    await expect(attempt).rejects.toThrow(/outside your assigned operational scope/)
    await expect(attempt).rejects.not.toBeInstanceOf(ConflictError)
  })

  it('refuses the task update and transition on scope instead of returning the task in a conflict', async () => {
    as('Mission coordinator', event('MT-2027'))
    const task = taskStore.get('TK-07')
    if (!task) throw new Error('TK-07 missing from the seed')
    const transition = transitionTask('TK-07', task.version + 5, 'BLOCK', 'Waiting')
    await expect(transition).rejects.toThrow(/outside your assigned operational scope/)
    await expect(transition).rejects.not.toBeInstanceOf(ConflictError)
    const update = updateTask('TK-07', task.version + 5, {
      title: task.title,
      description: task.description,
      ownerId: task.ownerId,
      collaboratorIds: task.collaboratorIds,
      eventId: 'MT-2027',
      due: task.due,
      requiredForEvent: task.requiredForEvent,
    })
    await expect(update).rejects.toThrow(/outside your assigned operational scope/)
    await expect(update).rejects.not.toBeInstanceOf(ConflictError)
  })
})
