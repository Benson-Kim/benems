import { formatDate } from '@/lib/dates'
import type { Duty, DutyChanges, DutyInput, MemberInput, Task, TaskInput, TeamMember } from '../api/types'
import { cleanLine } from './validation'
import { dutyScopeLabels, type DutyScopeType, type VolunteerRole } from './enums'

/** A draft is what the form would send. Comparing it with the record it started from gives the change to save. */

export const memberDraft = (member: TeamMember | null, roles: readonly VolunteerRole[] = []): MemberInput => ({
  name: member?.name ?? '',
  county: member?.county ?? '',
  since: member?.since ?? null,
  active_until: member?.active_until ?? null,
  on_leave: member?.on_leave ?? false,
  volunteer_roles: member?.volunteer_roles ?? [...roles],
})

export const cleanMember = (draft: MemberInput): MemberInput => ({ ...draft, name: cleanLine(draft.name), county: draft.county.trim() })

export const dutyDraft = (duty: Duty | null): DutyInput => ({
  member_id: duty?.member_id ?? '',
  duty: duty?.duty ?? 'LEADERSHIP',
  scope_type: duty?.scope_type ?? 'ORGANIZATION',
  scope_id: duty?.scope_id ?? null,
  from_date: duty?.from_date ?? null,
  until_date: duty?.until_date ?? null,
})

export const taskDraft = (task: Task | null): TaskInput => ({
  title: task?.title ?? '',
  description: task?.description ?? '',
  owner_id: task?.owner_id ?? '',
  collaborator_ids: task?.collaborators.map((c) => c.member_id) ?? [],
  event_id: task?.event_id ?? null,
  session_id: task?.session_id ?? null,
  due_date: task?.due_date ?? null,
  required_for_event: task?.required_for_event ?? false,
})

export const cleanTask = (draft: TaskInput): TaskInput => ({ ...draft, title: cleanLine(draft.title), description: draft.description.trim() })

const sorted = (value: unknown): unknown => (Array.isArray(value) ? [...value].sort() : value)
const isSame = (a: unknown, b: unknown) => JSON.stringify(sorted(a)) === JSON.stringify(sorted(b))

/** The fields that differ, with their new values. */
export function changesOf<T extends object>(from: T, to: T): Partial<T> {
  const names = Object.keys(from) as (keyof T)[]
  return Object.fromEntries(names.filter((name) => !isSame(from[name], to[name])).map((name) => [name, to[name]])) as Partial<T>
}

/** The holder and the kind of duty are fixed once it is given; a handover moves it on. */
export function dutyChanges(from: DutyInput, to: DutyInput): Partial<DutyChanges> {
  const { scope_type, scope_id, from_date, until_date } = to
  return changesOf<DutyChanges>(
    { scope_type: from.scope_type, scope_id: from.scope_id, from_date: from.from_date, until_date: from.until_date },
    { scope_type, scope_id, from_date, until_date },
  )
}

/** Fields that mean something only together, so nobody's half of one is joined to somebody else's. */
const PAIRS: readonly (readonly string[])[] = [
  ['scope_type', 'scope_id'],
  ['event_id', 'session_id'],
]

/** The latest record with this person's own changes on top. */
export function rebased<T extends object>(base: T, draft: T, latest: T): T {
  const mine: Record<string, unknown> = { ...changesOf(base, draft) }
  for (const pair of PAIRS) {
    if (pair.some((name) => name in mine)) for (const name of pair) mine[name] = draft[name as keyof T]
  }
  return { ...latest, ...mine }
}

export const fieldLabels: Record<keyof MemberInput | keyof DutyInput | keyof TaskInput, string> = {
  name: 'Full name',
  county: 'County',
  since: 'Since',
  active_until: 'Active until',
  on_leave: 'On leave',
  volunteer_roles: 'Volunteer roles',
  member_id: 'Member',
  duty: 'Duty',
  scope_type: 'Scope',
  scope_id: 'Event or school',
  from_date: 'First day',
  until_date: 'Last day',
  title: 'Title',
  description: 'Description',
  owner_id: 'Owner',
  collaborator_ids: 'Collaborators',
  event_id: 'Event',
  session_id: 'Retreat session',
  due_date: 'Due date',
  required_for_event: 'Required for the event',
}

export interface Overlap {
  /** The fields somebody else changed. */
  readonly theirs: string[]
  /** Those of them this person changed too, with what the field holds now, where that can be put in words. */
  readonly both: { label: string; now: string | null }[]
}

const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/

function inWords(name: string, value: unknown): string | null {
  if (name.endsWith('_id') || name.endsWith('_ids')) return null
  if (name === 'scope_type') return dutyScopeLabels[value as DutyScopeType]
  if (typeof value === 'boolean') return value ? 'Yes' : 'No'
  if (Array.isArray(value)) return value.join(', ') || 'None'
  if (typeof value === 'string' && value) return ISO_DATE.test(value) ? formatDate(value) : value
  return 'Empty'
}

/**
 * Where somebody else's changes meet this person's. A field that now holds what this person typed is left out:
 * that is their own save coming back, or two people who agree.
 */
export function overlapOf<T extends object>(base: T, draft: T, latest: T): Overlap {
  const labelOf = (name: string) => fieldLabels[name as keyof typeof fieldLabels]
  const mine = changesOf(base, draft)
  const apart = changesOf(draft, latest)
  const theirs = Object.keys(changesOf(base, latest)).filter((name) => name in apart)
  return {
    theirs: theirs.map(labelOf),
    both: theirs.filter((name) => name in mine).map((name) => ({ label: labelOf(name), now: inWords(name, latest[name as keyof T]) })),
  }
}
