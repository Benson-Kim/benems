import { changesOf, type DraftWords } from '@/lib/records/drafts'
import type { Duty, DutyChanges, DutyInput, MemberInput, Task, TaskInput, TeamMember } from '../api/types'
import { cleanLine } from './validation'
import { dutyScopeLabels, type DutyScopeType, type VolunteerRole } from './enums'

export { changesOf }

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

/** The holder and the kind of duty are fixed once it is given; a handover moves it on. */
export function dutyChanges(from: DutyInput, to: DutyInput): Partial<DutyChanges> {
  const { scope_type, scope_id, from_date, until_date } = to
  return changesOf<DutyChanges>(
    { scope_type: from.scope_type, scope_id: from.scope_id, from_date: from.from_date, until_date: from.until_date },
    { scope_type, scope_id, from_date, until_date },
  )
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

export const draftWords: DraftWords = {
  labels: fieldLabels,
  pairs: [
    ['scope_type', 'scope_id'],
    ['event_id', 'session_id'],
  ],
  inWords: (name, value) => (name === 'scope_type' ? dutyScopeLabels[value as DutyScopeType] : null),
}
