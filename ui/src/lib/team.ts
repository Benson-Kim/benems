import { eventStore } from './eventStore'
import type { Page } from './beneficiaryList'
import { localTodayIso } from './dates'
import { eventLink } from './events'
import { teamMemberStore, type StoredTeamMember } from './teamMembers'
import { memberName } from './missions'
import { actorHasOrgScope, canAccessSection, grantIsLive } from './permissions'
import { signedInUser } from './session'
import { applySort, type SortState, type SortValue } from './sort'
import type { DutyAssignment, DutyScope, DutyType, Task, TaskState, TeamMember } from './missionTypes'
import { dutyAssignments } from './teamData'
import { taskStore } from './taskStore'

export const taskStates: readonly TaskState[] = ['TODO', 'IN_PROGRESS', 'BLOCKED', 'DONE', 'CANCELLED']

const isOpen = (t: Task) => t.state !== 'DONE' && t.state !== 'CANCELLED'

export const isOverdue = (t: Task, today: string) => isOpen(t) && t.due !== null && t.due < today

export const isActive = (m: TeamMember, today: string) => m.activeUntil === null || m.activeUntil >= today

export interface LinkedEvent {
  title: string
  href: string
}

function scopeOf(scope: DutyScope): { label: string; event: LinkedEvent | null } {
  if (scope.kind === 'ORGANIZATION') return { label: 'Organisation', event: null }
  if (scope.kind === 'SCHOOL') return { label: scope.schoolName, event: null }
  const event = eventLink(scope.eventId)
  return { label: event?.title ?? 'Unknown event', event }
}

export interface MemberRow {
  id: string
  version: number
  name: string
  graduateId: string | null
  hasLogin: boolean
  activeUntil: string | null
  active: boolean
  duties: number
  openTasks: number
}

export interface DutyRow {
  id: string
  memberId: string
  duty: DutyType
  scope: string
  event: LinkedEvent | null
  from: string | null
  until: string | null
  handoverToId: string | null
}

export interface TeamSummary {
  activeMembers: number
  withoutLogin: number
  currentDuties: number
  allTasks: number
  openTasks: number
  overdueTasks: number
}

export interface Team {
  members: MemberRow[]
  archivedMembers: MemberRow[]
  duties: DutyRow[]
  summary: TeamSummary
}

const isCurrent = (d: DutyAssignment, today: string) => d.until === null || d.until >= today

const toDutyRow = (d: DutyAssignment): DutyRow => {
  const { label, event } = scopeOf(d.scope)
  return { id: d.id, memberId: d.memberId, duty: d.duty, scope: label, event, from: d.from, until: d.until, handoverToId: d.handoverToId }
}

const activeDuties = () =>
  dutyAssignments.filter((d) => {
    const member = teamMemberStore.get(d.memberId)
    return Boolean(member && !member.archivedAt)
  })

const activeTasks = () => taskStore.list().filter((t) => !t.archivedAt)

export const memberCommitments = (memberId: string, today = localTodayIso()) => ({
  duties: dutyAssignments.filter((d) => d.memberId === memberId && isCurrent(d, today)).length,
  openTasks: activeTasks().filter((t) => t.ownerId === memberId && isOpen(t)).length,
})

export async function fetchTeam(today = localTodayIso()): Promise<Team> {
  if (!canAccessSection(signedInUser, 'Team')) {
    return {
      members: [],
      archivedMembers: [],
      duties: [],
      summary: { activeMembers: 0, withoutLogin: 0, currentDuties: 0, allTasks: 0, openTasks: 0, overdueTasks: 0 },
    }
  }
  await Promise.all([teamMemberStore.refresh(), taskStore.refresh(), eventStore.refresh()])
  // Counts cover only tasks this person may list, so event-scoped staff never learn about other events' work
  const visible = taskVisibility()
  const stored = teamMemberStore.list()
  const tasks = activeTasks().filter(visible)
  const toMemberRow = (m: StoredTeamMember): MemberRow => ({
    id: m.id,
    version: m.version,
    name: m.name,
    graduateId: m.graduateId,
    hasLogin: m.userId !== null,
    activeUntil: m.activeUntil,
    active: isActive(m, today),
    duties: dutyAssignments.filter((d) => d.memberId === m.id && isCurrent(d, today)).length,
    openTasks: tasks.filter((t) => t.ownerId === m.id && isOpen(t)).length,
  })
  const members = stored.filter((m) => !m.archivedAt).map(toMemberRow)
  return {
    members,
    archivedMembers: stored.filter((m) => m.archivedAt).map(toMemberRow),
    duties: activeDuties().map(toDutyRow),
    summary: {
      activeMembers: members.filter((m) => m.active).length,
      withoutLogin: members.filter((m) => m.active && !m.hasLogin).length,
      currentDuties: activeDuties().filter((d) => isCurrent(d, today)).length,
      allTasks: tasks.length,
      openTasks: tasks.filter(isOpen).length,
      overdueTasks: tasks.filter((t) => isOverdue(t, today)).length,
    },
  }
}

export interface TaskRow {
  id: string
  title: string
  description: string
  ownerId: string
  collaborators: number
  event: LinkedEvent | null
  graduateId: string | null
  due: string | null
  requiredForEvent: boolean
  state: TaskState
  overdue: boolean
}

export interface TaskQuery {
  search: string
  owner: string | 'all'
  state: TaskState | 'all'
  page: number
  pageSize: number
  sort?: SortState | null
}

const toTaskRow = (t: Task, today: string): TaskRow => ({
  id: t.id,
  title: t.title,
  description: t.description,
  ownerId: t.ownerId,
  collaborators: t.collaboratorIds.length,
  event: t.eventId ? eventLink(t.eventId) : null,
  graduateId: t.graduateId,
  due: t.due,
  requiredForEvent: t.requiredForEvent,
  state: t.state,
  overdue: isOverdue(t, today),
})

const linkedTo = (t: TaskRow) => (t.graduateId ? `Graduate ${t.graduateId}` : t.event?.title)

/** The columns the task list can be sorted by, keyed as the table's sortKey */
const taskSortValues: Record<string, ((t: TaskRow) => SortValue) | undefined> = {
  title: (t) => t.title,
  owner: (t) => memberName(t.ownerId),
  linkedTo,
  due: (t) => t.due,
  state: (t) => taskStates.indexOf(t.state),
}

const openFirstThenDue = (a: Task, b: Task) =>
  Number(isOpen(b)) - Number(isOpen(a)) || (a.due ?? '9999').localeCompare(b.due ?? '9999')

/**
 * Team or Events staff see tasks inside their scope: organization scope sees every task, an event-scoped
 * role only tasks of its EVENT scopes. Anyone sees the tasks they own or collaborate on.
 */
function taskVisibility(): (t: Task) => boolean {
  const memberId = signedInUser.memberId
  const isMine = (t: Task) => Boolean(memberId) && (t.ownerId === memberId || t.collaboratorIds.includes(memberId))
  const staff = canAccessSection(signedInUser, 'Team') || canAccessSection(signedInUser, 'Events')
  if (!staff) return isMine
  if (actorHasOrgScope(signedInUser)) return () => true
  const eventIds = new Set(signedInUser.scope.flatMap((s) => (s.kind === 'EVENT' ? [s.eventId.trim()] : [])))
  return (t) => isMine(t) || (t.eventId !== null && eventIds.has(t.eventId.trim()))
}

export async function fetchTasks(query: TaskQuery, today = localTodayIso()): Promise<Page<TaskRow>> {
  if (signedInUser.authenticated === false || !grantIsLive(signedInUser.grantExpiresAt)) return { rows: [], total: 0 }
  const visible = taskVisibility()
  await Promise.all([taskStore.refresh(), teamMemberStore.refresh(), eventStore.refresh()])
  const term = query.search.trim().toLowerCase()
  const matches = activeTasks()
    .filter(
      (t) =>
        visible(t) &&
        (query.owner === 'all' || t.ownerId === query.owner) &&
        (query.state === 'all' || t.state === query.state) &&
        (!term || t.title.toLowerCase().includes(term) || t.description.toLowerCase().includes(term)),
    )
    .sort(openFirstThenDue)
  const ordered = applySort(
    matches.map((t) => toTaskRow(t, today)),
    query.sort,
    taskSortValues,
  )
  const pageSize = Math.max(1, Math.floor(query.pageSize) || 1)
  const page = Math.max(1, Math.floor(query.page) || 1)
  const start = (page - 1) * pageSize
  return { rows: ordered.slice(start, start + pageSize), total: matches.length }
}

/** Owners of the tasks the signed-in person may see, so the filter never names owners of hidden tasks. */
export const taskOwners = () => {
  if (signedInUser.authenticated === false || !grantIsLive(signedInUser.grantExpiresAt)) return []
  const visible = taskVisibility()
  return [...new Set(activeTasks().filter(visible).map((t) => t.ownerId))].sort((a, b) =>
    memberName(a).localeCompare(memberName(b)),
  )
}
