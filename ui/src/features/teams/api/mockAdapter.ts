import { authApi } from '@/lib/authApi'
import { isServerApiMode } from '@/lib/apiMode'
import { orgTodayIso } from '@/lib/dates'
import { dutyStore, type StoredDuty } from '@/lib/dutyStore'
import { StepUpRequiredError, UserFacingError } from '@/lib/errors'
import { activeEvents, eventStore } from '@/lib/eventStore'
import type { DutyScope } from '@/lib/missionTypes'
import { registerMockReset } from '@/lib/mockStore'
import { actorHasOrgScope, assertAllowed, can, canAccessSection, type AuthorizationContext } from '@/lib/permissions'
import { schoolNames } from '@/lib/schoolDirectory'
import { signedInUser } from '@/lib/session'
import { ConflictError, NotFoundError } from '@/lib/storeTypes'
import { rosterContext, taskContext, taskEventsFor } from '@/lib/teamAccess'
import * as roster from '@/lib/teamMemberActions'
import { memberName, statusOf, teamMemberStore, type StoredTeamMember } from '@/lib/teamMembers'
import { taskStore, type StoredTask } from '@/lib/taskStore'
import * as work from '@/lib/tasks'
import { isClosed, TASK_COMMANDS, type DutyPeriod, type TaskCommand, type TaskState } from '../model/enums'
import { taskDraft } from '../model/drafts'
import { accountIdProblem, dutyProblem, handoverProblem, handoverStart, memberProblem, needsReason, reasonProblem, taskProblem } from '../model/validation'
import type {
  ChangeOptions,
  CursorPage,
  Duty,
  DutyInput,
  MemberInput,
  Task,
  TaskHistoryStep,
  TaskInput,
  TaskQuery,
  TeamMember,
  TeamsApi,
} from './types'

const PAGE_SIZE = 25
const MEMBER_CHOICES = 50
/** The older records keep only their last edit, so a record nobody edited has this date. */
const SEEDED_AT = '2026-01-01T00:00:00Z'
const PARTICIPANT_COMMANDS: readonly TaskCommand[] = ['START', 'BLOCK', 'COMPLETE']

const today = () => orgTodayIso()

const refreshAll = () => Promise.all([teamMemberStore.refresh(), taskStore.refresh(), eventStore.refresh()])

function pageOf<T>(rows: readonly T[], cursor: string | null, limit = PAGE_SIZE): CursorPage<T> {
  const start = Number(cursor ?? 0)
  const end = start + limit
  return { items: rows.slice(start, end), next_cursor: end < rows.length ? String(end) : null }
}

const has = (text: string, search: string) => text.toLowerCase().includes(search.trim().toLowerCase())

// --- Who may see and do what

const isTeamStaff = () => canAccessSection(signedInUser, 'Team')
const isEventStaff = () => isTeamStaff() || canAccessSection(signedInUser, 'Events')
const isOrgTeamStaff = () => isTeamStaff() && actorHasOrgScope(signedInUser)

const inScope = (kind: 'EVENT' | 'SCHOOL', id: string) =>
  signedInUser.scope.some((s) => (s.kind === 'EVENT' ? kind === 'EVENT' && s.eventId === id : s.kind === 'SCHOOL' && kind === 'SCHOOL' && s.schoolName === id))

const ownMember = (): StoredTeamMember | null => {
  const own = signedInUser.memberId ? teamMemberStore.get(signedInUser.memberId) : null
  return own && !own.archivedAt ? own : null
}

const takesPart = (t: StoredTask) => {
  const own = ownMember()
  return own !== null && (t.ownerId === own.id || t.collaboratorIds.includes(own.id))
}

const mayOpenMember = (m: StoredTeamMember) => isOrgTeamStaff() || (!m.archivedAt && (isEventStaff() || m.id === signedInUser.memberId))

const mayOpenDuty = (d: StoredDuty) => {
  if (isOrgTeamStaff() || (ownMember() !== null && d.memberId === signedInUser.memberId)) return true
  if (!isTeamStaff() || d.scope.kind === 'ORGANIZATION') return false
  return d.scope.kind === 'EVENT' ? inScope('EVENT', d.scope.eventId) : inScope('SCHOOL', d.scope.schoolName)
}

const mayOpenTask = (t: StoredTask) => {
  const covers = actorHasOrgScope(signedInUser) || (t.eventId !== null && inScope('EVENT', t.eventId))
  if (isTeamStaff() && covers) return true
  return !t.archivedAt && ((isEventStaff() && covers) || takesPart(t))
}

const scopeContext = (scope: DutyScope): AuthorizationContext => ({ ...rosterContext(signedInUser), requiredScope: scope })
const mayManageDuty = (d: StoredDuty) => can(signedInUser, 'team.manage', scopeContext(d.scope))
const mayManageTask = (t: StoredTask) => can(signedInUser, 'team.manage', taskContext(signedInUser, t.eventId))
const seesAccounts = () => can(signedInUser, 'access.view') || can(signedInUser, 'access.grant')

function requireTeamStaff() {
  if (!isTeamStaff()) throw new UserFacingError('Only team staff can open the team list.', { code: 'permission_denied' })
}

/** Whether they may open it is decided before the version, so a stale version never reveals a record. */
function opened<T extends { version: number }>(record: T | null, mayOpen: (record: T) => boolean, version?: number): T {
  if (!record || !mayOpen(record)) throw new NotFoundError()
  if (version !== undefined && record.version !== version) throw new ConflictError(null)
  return record
}

const memberOf = (id: string, version?: number) => opened(teamMemberStore.get(id), mayOpenMember, version)
const dutyOf = (id: string, version?: number) => opened(dutyStore.get(id), mayOpenDuty, version)
const taskOf = (id: string, version?: number) => opened(taskStore.get(id), mayOpenTask, version)

// --- Writing

const replays = new Map<string, unknown>()
registerMockReset('teamsReplays', () => replays.clear())

/** A retry with the same key gets the first answer back, as the server does. */
async function once<T>(key: string, change: () => Promise<T>): Promise<T> {
  const mine = `${signedInUser.memberId}:${key}`
  if (replays.has(mine)) return replays.get(mine) as T
  await refreshAll()
  const answer = await change()
  replays.set(mine, answer)
  return answer
}

const refuse = (code: string, message: string): never => {
  throw new UserFacingError(message, { code })
}

function check(problem: string | null) {
  if (problem) refuse('validation_failed', problem)
}

function requireStepUp() {
  if (!authApi.hasRecentStepUp()) throw new StepUpRequiredError()
}

function requireTakesWork(id: string, onDay = today()) {
  const member = teamMemberStore.get(id)
  if (!member || member.archivedAt || statusOf(member, onDay) === 'Inactive') {
    refuse('team_member_unavailable', 'Duties and tasks can only be given to active team members.')
  }
}

// --- What is shown

const editedAt = (record: { edited?: { at: string } }) => record.edited?.at ?? SEEDED_AT

const periodOf = (d: StoredDuty): DutyPeriod => {
  if (d.until !== null && d.until < today()) return 'PAST'
  return d.from !== null && d.from > today() ? 'UPCOMING' : 'CURRENT'
}

const isOverdue = (t: StoredTask) => !isClosed(t.state) && t.due !== null && t.due < today()

const statusNow = (m: StoredTeamMember) => (m.archivedAt ? 'Inactive' : statusOf(m, today()))

const toMember = (m: StoredTeamMember): TeamMember => ({
  id: m.id,
  name: m.name,
  status: statusNow(m),
  county: m.county ?? '',
  since: m.since,
  active_until: m.activeUntil,
  on_leave: m.onLeave,
  volunteer_roles: [...m.roles],
  graduate_id: m.graduateId,
  has_login: m.userId !== null,
  user_id: seesAccounts() ? m.userId : null,
  current_duties: dutyStore.list().filter((d) => d.memberId === m.id && mayOpenDuty(d) && periodOf(d) === 'CURRENT').length,
  open_tasks: taskStore.list().filter((t) => t.ownerId === m.id && !t.archivedAt && !isClosed(t.state) && mayOpenTask(t)).length,
  archived_at: m.archivedAt,
  archive_reason: m.archiveReason ?? '',
  version: m.version,
  created_at: SEEDED_AT,
  updated_at: editedAt(m),
})

const eventName = (id: string) => eventStore.get(id)?.title ?? 'Unknown'

function placeOf(scope: DutyScope): Pick<Duty, 'scope_type' | 'scope_id' | 'scope_name'> {
  if (scope.kind === 'ORGANIZATION') return { scope_type: 'ORGANIZATION', scope_id: null, scope_name: null }
  if (scope.kind === 'SCHOOL') return { scope_type: 'SCHOOL', scope_id: scope.schoolName, scope_name: scope.schoolName }
  return { scope_type: 'EVENT', scope_id: scope.eventId, scope_name: eventName(scope.eventId) }
}

const toDuty = (d: StoredDuty): Duty => ({
  id: d.id,
  member_id: d.memberId,
  member_name: memberName(d.memberId),
  duty: d.duty,
  ...placeOf(d.scope),
  from_date: d.from,
  until_date: d.until,
  period: periodOf(d),
  handover_to_member_id: d.handoverToId,
  handover_to_member_name: d.handoverToId ? memberName(d.handoverToId) : null,
  can_manage: mayManageDuty(d),
  version: d.version,
  created_at: SEEDED_AT,
  updated_at: editedAt(d),
})

function mayTake(t: StoredTask, command: TaskCommand): boolean {
  if (mayManageTask(t)) return true
  const own = ownMember()
  return PARTICIPANT_COMMANDS.includes(command) && takesPart(t) && own !== null && statusOf(own, today()) !== 'Inactive'
}

const toTask = (t: StoredTask): Task => ({
  id: t.id,
  title: t.title,
  description: t.description,
  state: t.state,
  owner_id: t.ownerId,
  owner_name: memberName(t.ownerId),
  collaborators: t.collaboratorIds.map((id) => ({ member_id: id, name: memberName(id) })),
  event_id: t.eventId,
  event_name: t.eventId ? eventName(t.eventId) : null,
  session_id: null,
  session_name: null,
  graduate_id: t.graduateId,
  due_date: t.due,
  is_overdue: isOverdue(t),
  required_for_event: t.requiredForEvent,
  completed_at: t.completedAt,
  can_manage: mayManageTask(t),
  allowed_commands: t.archivedAt ? [] : TASK_COMMANDS.filter((c) => work.commandsFor(t.state).includes(c) && mayTake(t, c)),
  archived_at: t.archivedAt,
  archive_reason: t.archiveReason ?? '',
  version: t.version,
  created_at: t.history[0]?.at ?? SEEDED_AT,
  updated_at: editedAt(t),
})

const toHistory = (t: StoredTask): TaskHistoryStep[] =>
  t.history
    .map((change, index): TaskHistoryStep => {
      const isMove = change.kind === 'TRANSITION'
      return {
        id: `${t.id}-${index}`,
        kind: change.kind,
        from_state: isMove ? (change.from as TaskState) : null,
        to_state: isMove ? (change.to as TaskState) : null,
        from_owner_name: !isMove && change.from ? memberName(change.from) : null,
        to_owner_name: isMove ? null : memberName(change.to),
        reason: change.reason ?? '',
        actor_name: change.actor,
        occurred_at: change.at,
      }
    })
    .reverse()

// --- Members

const rosterInput = (input: MemberInput): roster.TeamMemberInput => ({
  name: input.name,
  roles: input.volunteer_roles,
  county: input.county || null,
  since: input.since,
  onLeave: input.on_leave,
  activeUntil: input.active_until,
})

const currentInput = (m: StoredTeamMember): MemberInput => ({
  name: m.name,
  county: m.county ?? '',
  since: m.since,
  active_until: m.activeUntil,
  on_leave: m.onLeave,
  volunteer_roles: m.roles,
})

const isMentioned = (id: string) =>
  dutyStore.list().some((d) => d.memberId === id || d.handoverToId === id) ||
  taskStore
    .list()
    .some((t) => t.ownerId === id || t.collaboratorIds.includes(id) || t.history.some((h) => h.kind !== 'TRANSITION' && (h.from === id || h.to === id)))

const changeAccount = (id: string, options: ChangeOptions, next: (m: StoredTeamMember) => Pick<StoredTeamMember, 'userId' | 'lastUserId'>) =>
  once(options.key, async () => {
    assertAllowed(signedInUser, 'access.grant', rosterContext(signedInUser))
    requireStepUp()
    const m = memberOf(id, options.version)
    return toMember(await teamMemberStore.updateAsync(id, options.version, next(m)))
  })

// --- Duties and tasks

const scopeOf = ({ scope_type, scope_id }: Pick<DutyInput, 'scope_type' | 'scope_id'>): DutyScope => {
  if (scope_type === 'EVENT') return { kind: 'EVENT', eventId: scope_id ?? '' }
  return scope_type === 'SCHOOL' ? { kind: 'SCHOOL', schoolName: scope_id ?? '' } : { kind: 'ORGANIZATION' }
}

function requireRegistered(scope: DutyScope) {
  const isKnown =
    scope.kind === 'ORGANIZATION' ||
    (scope.kind === 'EVENT' ? eventStore.get(scope.eventId) !== null : (schoolNames as readonly string[]).includes(scope.schoolName))
  if (!isKnown) refuse('validation_failed', 'Choose an event or school that is still registered.')
}

function manageableDuty(id: string, version: number): StoredDuty {
  const d = dutyOf(id, version)
  assertAllowed(signedInUser, 'team.manage', scopeContext(d.scope))
  if (d.handoverToId !== null) refuse('duty_handed_over', 'This duty has been handed over and can no longer change.')
  return d
}

const workInput = (input: TaskInput): work.TaskInput => ({
  title: input.title,
  description: input.description,
  ownerId: input.owner_id,
  collaboratorIds: input.collaborator_ids,
  eventId: input.event_id,
  due: input.due_date,
  requiredForEvent: input.required_for_event,
})

const matches = (t: StoredTask, query: TaskQuery) =>
  (has(t.title, query.search) || has(t.description, query.search)) &&
  (query.show === '' || (query.show === 'OPEN' ? !isClosed(t.state) : query.show === 'OVERDUE' ? isOverdue(t) : t.state === query.show)) &&
  (query.owner === '' || t.ownerId === query.owner) &&
  (!query.mine || takesPart(t))

const taskOrders: Record<TaskQuery['sort'], (rows: StoredTask[]) => StoredTask[]> = {
  created_at: (rows) => rows,
  '-created_at': (rows) => [...rows].reverse(),
  title: (rows) => [...rows].sort((a, b) => a.title.localeCompare(b.title)),
  '-updated_at': (rows) => [...rows].sort((a, b) => editedAt(b).localeCompare(editedAt(a))),
}

const manageableTask = (id: string, version: number): StoredTask => {
  const t = taskOf(id, version)
  assertAllowed(signedInUser, 'team.manage', taskContext(signedInUser, t.eventId))
  return t
}

const count = <T>(rows: readonly T[], test: (row: T) => boolean) => rows.filter(test).length

/** The browser's own records, under the server's rules. They are the ones the older pages read and change. */
export const mockTeamsApi: TeamsApi = {
  getSummary: async () => {
    requireTeamStaff()
    await refreshAll()
    const members = teamMemberStore.list().filter((m) => !m.archivedAt && mayOpenMember(m))
    const volunteers = members.filter((m) => m.roles.length > 0)
    const tasks = taskStore.list().filter((t) => !t.archivedAt && mayOpenTask(t))
    const is = (status: TeamMember['status']) => (m: StoredTeamMember) => statusNow(m) === status
    return {
      as_of: today(),
      members: {
        active: count(members, is('Active')),
        on_leave: count(members, is('On Leave')),
        inactive: count(members, is('Inactive')),
        without_login: count(members, (m) => statusNow(m) !== 'Inactive' && m.userId === null),
      },
      volunteers: {
        total: volunteers.length,
        active: count(volunteers, is('Active')),
        on_leave: count(volunteers, is('On Leave')),
        case_owners: count(volunteers, (m) => statusNow(m) === 'Active' && m.roles.includes('Case Owner')),
      },
      current_duties: count(dutyStore.list(), (d) => mayOpenDuty(d) && periodOf(d) === 'CURRENT'),
      tasks: {
        total: tasks.length,
        open: count(tasks, (t) => !isClosed(t.state)),
        blocked: count(tasks, (t) => t.state === 'BLOCKED'),
        overdue: count(tasks, isOverdue),
      },
    }
  },

  getMyMember: async () => {
    await refreshAll()
    const own = ownMember()
    return own ? toMember(own) : null
  },
  listMembers: async (query, cursor) => {
    requireTeamStaff()
    await refreshAll()
    const rows = teamMemberStore
      .list()
      .filter(
        (m) =>
          mayOpenMember(m) &&
          Boolean(m.archivedAt) === query.archived &&
          (has(m.name, query.search) || has(m.county ?? '', query.search)) &&
          (query.status === '' || statusOf(m, today()) === query.status) &&
          (query.role === '' || m.roles.includes(query.role)) &&
          (!query.volunteersOnly || m.roles.length > 0),
      )
    const byName = [...rows].sort((a, b) => a.name.localeCompare(b.name))
    const ordered = query.sort === 'name' ? byName : query.sort === '-name' ? byName.reverse() : [...rows].reverse()
    return pageOf(ordered.map(toMember), cursor)
  },
  getMember: async (id) => {
    requireTeamStaff()
    await teamMemberStore.refreshOne(id)
    return toMember(memberOf(id))
  },
  createMember: (input, { key }) =>
    once(key, async () => {
      assertAllowed(signedInUser, 'team.manage', rosterContext(signedInUser))
      check(memberProblem(input))
      return toMember(await roster.createTeamMember(rosterInput(input)))
    }),
  updateMember: (id, changes, { key, version }) =>
    once(key, async () => {
      const m = memberOf(id, version)
      const next = { ...currentInput(m), ...changes }
      check(memberProblem(next))
      return toMember(await roster.updateTeamMember(m, rosterInput(next)))
    }),
  archiveMember: (id, reason, { key, version }) =>
    once(key, async () => {
      check(reasonProblem(reason))
      return toMember(await roster.archiveTeamMember(memberOf(id, version), reason))
    }),
  restoreMember: (id, { key, version }) => once(key, async () => toMember(await roster.restoreTeamMember(memberOf(id, version)))),
  deleteMember: (id, { key, version }) =>
    once(key, async () => {
      assertAllowed(signedInUser, 'team.delete', rosterContext(signedInUser))
      requireStepUp()
      const m = memberOf(id, version)
      if (m.userId !== null) refuse('team_member_account', 'Unlink this team member’s account before deleting them.')
      if (isMentioned(id)) refuse('team_member_in_use', 'This team member still appears in duties or tasks, so the record must stay.')
      await roster.deleteTeamMember(m)
    }),
  linkAccount: (id, userId, options) =>
    changeAccount(id, options, (m) => {
      check(accountIdProblem(userId))
      if (m.archivedAt) refuse('team_member_archived', 'This team member is archived. Restore them first.')
      if (m.userId !== null) refuse('team_member_account', 'This team member already has an account. Unlink it first.')
      if (teamMemberStore.list().some((other) => other.userId === userId)) {
        refuse('team_member_account', 'That account is already linked to another team member.')
      }
      const last = m.lastUserId ?? null
      if (last !== null && last !== userId && isMentioned(id)) {
        refuse(
          'team_member_account',
          'Records already name this team member, so only the account they had can be linked again. For a different person, add a new team member.',
        )
      }
      return { userId, lastUserId: userId }
    }),
  unlinkAccount: (id, options) =>
    changeAccount(id, options, (m) => {
      if (m.userId === null) refuse('team_member_account', 'This team member has no account to unlink.')
      return { userId: null, lastUserId: isMentioned(id) ? m.userId : null }
    }),

  listDuties: async (query, cursor) => {
    await refreshAll()
    const rows = dutyStore
      .list()
      .filter(
        (d) =>
          mayOpenDuty(d) &&
          (query.duty === '' || d.duty === query.duty) &&
          (query.scope === '' || d.scope.kind === query.scope) &&
          (query.period === '' || periodOf(d) === query.period),
      )
    return pageOf([...rows].reverse().map(toDuty), cursor)
  },
  getDuty: async (id) => {
    await refreshAll()
    return toDuty(dutyOf(id))
  },
  createDuty: (input, { key }) =>
    once(key, async () => {
      const scope = scopeOf(input)
      check(dutyProblem(input))
      assertAllowed(signedInUser, 'team.manage', scopeContext(scope))
      requireRegistered(scope)
      requireTakesWork(input.member_id)
      const { member_id: memberId, duty, from_date: from, until_date: until } = input
      return toDuty(await dutyStore.createAsync({ memberId, duty, scope, from, until, handoverToId: null }))
    }),
  updateDuty: (id, changes, { key, version }) =>
    once(key, async () => {
      const d = manageableDuty(id, version)
      const next: DutyInput = { ...placeOf(d.scope), member_id: d.memberId, duty: d.duty, from_date: d.from, until_date: d.until, ...changes }
      const scope = scopeOf(next)
      check(dutyProblem(next))
      assertAllowed(signedInUser, 'team.manage', scopeContext(scope))
      requireRegistered(scope)
      return toDuty(await dutyStore.updateAsync(id, version, { scope, from: next.from_date, until: next.until_date }))
    }),
  handOverDuty: (id, input, { key, version }) =>
    once(key, async () => {
      const d = manageableDuty(id, version)
      check(handoverProblem(input, { member_id: d.memberId, from_date: d.from }))
      const starts = handoverStart(input.until_date)
      requireTakesWork(input.to_member_id, starts > today() ? starts : today())
      const handed = await dutyStore.updateAsync(id, version, { until: input.until_date, handoverToId: input.to_member_id })
      const next = await dutyStore.createAsync({
        memberId: input.to_member_id,
        duty: d.duty,
        scope: d.scope,
        from: starts,
        until: null,
        handoverToId: null,
      })
      return { handed_over: toDuty(handed), next_duty: toDuty(next) }
    }),

  listTasks: async (query, cursor) => {
    await refreshAll()
    const rows = taskStore.list().filter((t) => mayOpenTask(t) && Boolean(t.archivedAt) === query.archived && matches(t, query))
    return pageOf(taskOrders[query.sort](rows).map(toTask), cursor)
  },
  getTask: async (id) => {
    await refreshAll()
    return toTask(taskOf(id))
  },
  listTaskHistory: async (id, cursor) => {
    await refreshAll()
    return pageOf(toHistory(taskOf(id)), cursor)
  },
  createTask: (input, { key }) =>
    once(key, async () => {
      check(taskProblem(input))
      return toTask(await work.createTask(workInput(input)))
    }),
  updateTask: (id, changes, { key, version }) =>
    once(key, async () => {
      const t = taskOf(id, version)
      const next = { ...taskDraft(toTask(t)), ...changes }
      check(taskProblem(next))
      return toTask(await work.updateTask(id, version, workInput(next)))
    }),
  moveTask: (id, { command, reason }, { key, version }) =>
    once(key, async () => {
      const t = taskOf(id, version)
      if (!mayTake(t, command)) {
        const isShared = PARTICIPANT_COMMANDS.includes(command)
        const who = isShared ? 'Only the people on this task, or a coordinator, can change its progress.' : 'Only a coordinator can cancel or reopen a task.'
        refuse('permission_denied', who)
      }
      if (needsReason(command)) check(reasonProblem(reason))
      return toTask(await work.transitionTask(id, version, command, reason))
    }),
  archiveTask: (id, reason, { key, version }) =>
    once(key, async () => {
      manageableTask(id, version)
      check(reasonProblem(reason))
      return toTask(await taskStore.archiveAsync(id, version, reason))
    }),
  restoreTask: (id, { key, version }) =>
    once(key, async () => {
      manageableTask(id, version)
      return toTask(await taskStore.restoreAsync(id, version))
    }),

  listMemberChoices: async (search) => {
    requireTeamStaff()
    await refreshAll()
    const found = teamMemberStore
      .list()
      .filter((m) => mayOpenMember(m) && !m.archivedAt && (has(m.name, search) || has(m.county ?? '', search)))
      .sort((a, b) => a.name.localeCompare(b.name))
    return {
      members: found
        .slice(0, MEMBER_CHOICES)
        .filter((m) => statusNow(m) !== 'Inactive')
        .map((m) => ({ id: m.id, name: m.name, status: statusNow(m) })),
      isPartial: found.length > MEMBER_CHOICES,
    }
  },
  listPlaces: async (kind) => {
    await eventStore.refresh()
    if (kind === 'EVENT') {
      const events = taskEventsFor(signedInUser, activeEvents())
      return { places: events.map((e) => ({ id: e.id, name: e.title })), isPartial: false }
    }
    // The demo registers no retreat sessions of its own.
    if (kind === 'RETREAT_SESSION') return { places: [], isPartial: false }
    const schools = schoolNames.filter((name) => can(signedInUser, 'team.manage', scopeContext({ kind: 'SCHOOL', schoolName: name })))
    return { places: schools.map((name) => ({ id: name, name })), isPartial: false }
  },
}

// A store follows other tabs only while something listens to it. Otherwise this tab would check a change
// against its own old copy, accept it, and save over what the other tab did.
if (!isServerApiMode) for (const store of [teamMemberStore, taskStore, eventStore]) store.subscribe(() => undefined)
