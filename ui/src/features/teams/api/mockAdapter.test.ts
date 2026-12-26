import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { authApi } from '@/lib/authApi'
import { StepUpRequiredError } from '@/lib/errors'
import type { DutyScope } from '@/lib/missionTypes'
import { resetMockData } from '@/lib/mockStore'
import { setViewAs, signInSession, signOutSession } from '@/lib/session'
import { ConflictError, NotFoundError } from '@/lib/storeTypes'
import { taskStore } from '@/lib/taskStore'
import { fetchTeam } from '@/lib/team'
import { teamMemberStore } from '@/lib/teamMembers'
import { archiveTeamMember } from '@/lib/teamMemberActions'
import { stubMemoryStorage } from '@/lib/testStorage'
import { mockTeamsApi as api } from './mockAdapter'
import type { DutyInput, MemberQuery, TaskInput, TaskQuery } from './types'

const org: DutyScope[] = [{ kind: 'ORGANIZATION' }]
const mission: DutyScope[] = [{ kind: 'EVENT', eventId: 'MT-2027' }]
const as = (role: string, scope: DutyScope[] = org, memberId = 'VOL-001') =>
  signInSession({ memberId, name: 'Amani Test', initials: 'AT', role, scope })

const everyone: MemberQuery = { search: '', status: '', role: '', archived: false, sort: 'name', volunteersOnly: false }
const everyTask: TaskQuery = { search: '', show: '', owner: '', mine: false, archived: false, sort: '-created_at' }
const newMember = { name: 'Neema Test', county: 'Meru', since: null, active_until: null, on_leave: false, volunteer_roles: [] }
const newTask: TaskInput = {
  title: 'Print badges',
  description: '',
  owner_id: 'TM-02',
  collaborator_ids: [],
  event_id: null,
  session_id: null,
  due_date: null,
  required_for_event: false,
}
const newDuty: DutyInput = { member_id: 'TM-02', duty: 'PSS', scope_type: 'ORGANIZATION', scope_id: null, from_date: '2026-01-01', until_date: null }

let keys = 0
const key = () => ({ key: `key-${(keys += 1)}` })
const at = (version: number) => ({ ...key(), version })
const code = (value: string) => expect.objectContaining({ code: value }) as unknown
const taskIds = async (query: Partial<TaskQuery> = {}) => (await api.listTasks({ ...everyTask, ...query }, null)).items.map((t) => t.id)
const stepUp = () => authApi.verifyStepUp({ kind: 'totp', code: '123456' })

beforeEach(() => {
  stubMemoryStorage()
  as('System Admin')
  resetMockData()
  authApi.clearStepUp()
})
afterEach(() => {
  setViewAs(null)
  signOutSession()
  vi.unstubAllGlobals()
})

describe('members', () => {
  it('are added once however often the same save is sent', async () => {
    const options = key()
    const first = await api.createMember(newMember, options)
    expect(await api.createMember(newMember, options)).toEqual(first)
    expect((await api.listMembers({ ...everyone, search: 'Neema' }, null)).items).toHaveLength(1)
  })

  it('keep what a partial change leaves out, and refuse an old version', async () => {
    const before = await api.getMember('VOL-005')
    const saved = await api.updateMember('VOL-005', { on_leave: true }, at(before.version))
    expect(saved).toMatchObject({ name: before.name, county: before.county, since: before.since, volunteer_roles: ['Mentor'], status: 'On Leave' })
    await expect(api.updateMember('VOL-005', { county: 'Meru' }, at(before.version))).rejects.toBeInstanceOf(ConflictError)
  })

  it('come a page at a time', async () => {
    for (let n = 0; n < 10; n += 1) await api.createMember({ ...newMember, name: `Neema Test${'abcdefghij'[n]}` }, key())
    const first = await api.listMembers(everyone, null)
    const rest = await api.listMembers(everyone, first.next_cursor)
    expect(first.items).toHaveLength(25)
    expect(rest.next_cursor).toBeNull()
    expect(new Set([...first.items, ...rest.items].map((m) => m.id)).size).toBe(first.items.length + rest.items.length)
  })

  it('are deleted only once archived, unlinked and named nowhere', async () => {
    const added = await api.createMember(newMember, key())
    await expect(api.deleteMember(added.id, at(added.version))).rejects.toBeInstanceOf(StepUpRequiredError)
    await stepUp()
    await expect(api.deleteMember(added.id, at(added.version))).rejects.toThrow()
    const archived = await api.archiveMember(added.id, 'Added by mistake', at(added.version))
    await api.deleteMember(added.id, at(archived.version))
    await expect(api.getMember(added.id)).rejects.toBeInstanceOf(NotFoundError)

    const holder = await api.getMember('TM-02')
    const gone = await api.archiveMember('TM-02', 'Moved away', at(holder.version))
    await expect(api.deleteMember('TM-02', at(gone.version))).rejects.toEqual(code('team_member_in_use'))
  })

  it('are linked to one account each, after a check', async () => {
    const member = await api.getMember('TM-02')
    await expect(api.linkAccount('TM-02', 'USR-099', at(member.version))).rejects.toBeInstanceOf(StepUpRequiredError)
    await stepUp()
    await expect(api.linkAccount('TM-02', 'USR-014', at(member.version))).rejects.toEqual(code('team_member_account'))
    const linked = await api.linkAccount('TM-02', 'USR-099', at(member.version))
    expect(linked).toMatchObject({ has_login: true, user_id: 'USR-099' })
    await expect(api.linkAccount('TM-02', 'USR-098', at(linked.version))).rejects.toEqual(code('team_member_account'))
    expect(await api.unlinkAccount('TM-02', at(linked.version))).toMatchObject({ has_login: false, user_id: null })
  })

  it('keep their account once a duty or task names them', async () => {
    await stepUp()
    const { id, version } = await api.createMember({ ...newMember, name: 'Zawadi Test' }, key())
    const linked = await api.linkAccount(id, 'USR-099', at(version))
    const corrected = await api.unlinkAccount(id, at(linked.version))
    const second = await api.linkAccount(id, 'USR-098', at(corrected.version))
    await api.createDuty({ ...newDuty, member_id: id }, key())
    const unlinked = await api.unlinkAccount(id, at(second.version))
    await expect(api.linkAccount(id, 'USR-099', at(unlinked.version))).rejects.toEqual(code('team_member_account'))
    expect(await api.linkAccount(id, 'USR-098', at(unlinked.version))).toMatchObject({ user_id: 'USR-098' })
  })

  it('show account ids only to people who administer access', async () => {
    expect((await api.getMember('TM-01')).user_id).toBe('USR-014')
    as('Leadership coordinator')
    expect(await api.getMember('TM-01')).toMatchObject({ has_login: true, user_id: null })
    await stepUp()
    await expect(api.unlinkAccount('TM-01', at(1))).rejects.toThrow()
  })
})

describe('duties', () => {
  it('pass to the next person the day after the last day, and then stay as they are', async () => {
    const duty = await api.createDuty(newDuty, key())
    const receipt = await api.handOverDuty(duty.id, { to_member_id: 'TM-03', until_date: '2026-12-31' }, at(duty.version))
    expect(receipt.handed_over).toMatchObject({ until_date: '2026-12-31', handover_to_member_id: 'TM-03' })
    expect(receipt.next_duty).toMatchObject({ member_id: 'TM-03', duty: 'PSS', from_date: '2027-01-01', until_date: null })
    const change = api.updateDuty(duty.id, { until_date: null }, at(receipt.handed_over.version))
    await expect(change).rejects.toEqual(code('duty_handed_over'))
  })

  it('go only to people who are still on the team', async () => {
    await expect(api.createDuty({ ...newDuty, member_id: 'VOL-008' }, key())).rejects.toEqual(code('team_member_unavailable'))
    await expect(api.createDuty({ ...newDuty, scope_type: 'SCHOOL', scope_id: 'No such school' }, key())).rejects.toEqual(code('validation_failed'))
  })

  it('stay inside the scope of the person giving them', async () => {
    as('Event coordinator', mission)
    await expect(api.createDuty(newDuty, key())).rejects.toThrow()
    expect(await api.createDuty({ ...newDuty, scope_type: 'EVENT', scope_id: 'MT-2027' }, key())).toMatchObject({ can_manage: true })
    const seen = (await api.listDuties({ duty: '', scope: '', period: '' }, null)).items
    expect(seen.every((d) => d.scope_id === 'MT-2027')).toBe(true)
    await expect(api.getDuty('DA-01')).rejects.toBeInstanceOf(NotFoundError)
  })
})

describe('tasks', () => {
  it('can be moved on by the people on them, but cancelled only by a coordinator', async () => {
    as('Content editor', org, 'TM-07')
    const task = await api.getTask('TK-02')
    expect(task).toMatchObject({ can_manage: false, allowed_commands: ['BLOCK', 'COMPLETE'] })
    await expect(api.moveTask('TK-02', { command: 'CANCEL', reason: 'Not needed' }, at(task.version))).rejects.toEqual(code('permission_denied'))
    const blocked = await api.moveTask('TK-02', { command: 'BLOCK', reason: 'No reply yet' }, at(task.version))
    expect(blocked.state).toBe('BLOCKED')
    const [step] = (await api.listTaskHistory('TK-02', null)).items
    expect(step).toMatchObject({ kind: 'TRANSITION', from_state: 'IN_PROGRESS', to_state: 'BLOCKED', reason: 'No reply yet', actor_name: 'Amani Test' })
  })

  it('are hidden from people who neither run nor work on them', async () => {
    as('Content editor', org, 'TM-07')
    expect(await taskIds()).toEqual(['TK-02'])
    await expect(api.getTask('TK-07')).rejects.toBeInstanceOf(NotFoundError)
    // Told apart from a stale version only by someone who may read it.
    await expect(api.moveTask('TK-07', { command: 'COMPLETE', reason: '' }, at(99))).rejects.toBeInstanceOf(NotFoundError)
  })

  it('answer the filters', async () => {
    expect(await taskIds({ show: 'BLOCKED' })).toEqual(['TK-03'])
    expect(await taskIds({ owner: 'TM-10' })).toEqual(['TK-08', 'TK-06'])
    expect(await taskIds({ search: 'BUS quote' })).toEqual(['TK-04'])
    expect(await taskIds({ show: 'OPEN' })).not.toContain('TK-01')
  })

  it('leave the list when archived and come back when restored', async () => {
    const task = await api.getTask('TK-07')
    const archived = await api.archiveTask('TK-07', 'No longer needed', at(task.version))
    expect(archived.allowed_commands).toEqual([])
    expect(await taskIds()).not.toContain('TK-07')
    expect(await taskIds({ archived: true })).toEqual(['TK-07'])
    await api.restoreTask('TK-07', at(archived.version))
    expect(await taskIds()).toContain('TK-07')
  })
})

describe('the older pages', () => {
  it('see what is changed here, and the other way round', async () => {
    const member = await api.createMember(newMember, key())
    expect(teamMemberStore.get(member.id)?.name).toBe('Neema Test')
    const task = await api.createTask({ ...newTask, owner_id: member.id }, key())
    expect(taskStore.get(task.id)?.ownerId).toBe(member.id)
    await api.createDuty({ ...newDuty, member_id: member.id }, key())
    const row = (await fetchTeam()).members.find((m) => m.id === member.id)
    expect(row).toMatchObject({ duties: 1, openTasks: 1 })

    const stored = teamMemberStore.get('VOL-009')
    if (!stored) throw new Error('The seed has no VOL-009')
    await archiveTeamMember(stored, 'Moved away')
    expect(await api.getMember('VOL-009')).toMatchObject({ archive_reason: 'Moved away', status: 'Inactive' })
  })
})

describe('the figures', () => {
  it('agree with the lists they stand above', async () => {
    const summary = await api.getSummary()
    const members = await api.listMembers(everyone, null)
    expect(summary.members.active).toBe(members.items.filter((m) => m.status === 'Active').length)
    expect(summary.tasks.open).toBe((await taskIds({ show: 'OPEN' })).length)
    expect(summary.current_duties).toBe((await api.listDuties({ duty: '', scope: '', period: 'CURRENT' }, null)).items.length)
  })

  it('count only what an event’s coordinator may see', async () => {
    as('Event coordinator', mission)
    expect((await api.getSummary()).tasks.total).toBe((await taskIds()).length)
    expect(await taskIds()).not.toContain('TK-07')
  })
})
