import type {
  DutyPeriod,
  DutyScopeType,
  DutyType,
  MemberSort,
  MemberStatus,
  TaskChangeKind,
  TaskCommand,
  TaskShow,
  TaskSort,
  TaskState,
  VolunteerRole,
} from '../model/enums'

export interface CursorPage<T> {
  items: T[]
  next_cursor: string | null
}

// --- Members

export interface TeamMember {
  id: string
  name: string
  status: MemberStatus
  county: string
  since: string | null
  active_until: string | null
  on_leave: boolean
  volunteer_roles: VolunteerRole[]
  graduate_id: string | null
  has_login: boolean
  /** Null unless the viewer administers accounts. */
  user_id: string | null
  current_duties: number
  open_tasks: number
  archived_at: string | null
  archive_reason: string
  version: number
  created_at: string
  updated_at: string
}

export interface MemberInput {
  name: string
  county: string
  since: string | null
  active_until: string | null
  on_leave: boolean
  volunteer_roles: VolunteerRole[]
}

export interface MemberFilters {
  search: string
  status: MemberStatus | ''
  role: VolunteerRole | ''
  archived: boolean
  sort: MemberSort
}

export interface MemberQuery extends MemberFilters {
  volunteersOnly: boolean
}

export interface TeamSummary {
  as_of: string
  members: { active: number; on_leave: number; inactive: number; without_login: number }
  volunteers: { total: number; active: number; on_leave: number; case_owners: number }
  current_duties: number
  tasks: { total: number; open: number; blocked: number; overdue: number }
}

// --- Duties

export interface Duty {
  id: string
  member_id: string
  member_name: string
  duty: DutyType
  scope_type: DutyScopeType
  scope_id: string | null
  scope_name: string | null
  from_date: string | null
  until_date: string | null
  period: DutyPeriod
  handover_to_member_id: string | null
  handover_to_member_name: string | null
  can_manage: boolean
  version: number
  created_at: string
  updated_at: string
}

export interface DutyChanges {
  scope_type: DutyScopeType
  scope_id: string | null
  from_date: string | null
  until_date: string | null
}

export interface DutyInput extends DutyChanges {
  member_id: string
  duty: DutyType
}

export interface HandoverInput {
  to_member_id: string
  until_date: string
}

export interface HandoverReceipt {
  handed_over: Duty
  next_duty: Duty
}

export interface DutyQuery {
  duty: DutyType | ''
  scope: DutyScopeType | ''
  period: DutyPeriod | ''
}

// --- Tasks

export interface Task {
  id: string
  title: string
  description: string
  state: TaskState
  owner_id: string
  owner_name: string
  collaborators: { member_id: string; name: string }[]
  event_id: string | null
  event_name: string | null
  session_id: string | null
  session_name: string | null
  graduate_id: string | null
  due_date: string | null
  is_overdue: boolean
  required_for_event: boolean
  completed_at: string | null
  can_manage: boolean
  allowed_commands: TaskCommand[]
  archived_at: string | null
  archive_reason: string
  version: number
  created_at: string
  updated_at: string
}

export interface TaskInput {
  title: string
  description: string
  owner_id: string
  collaborator_ids: string[]
  event_id: string | null
  session_id: string | null
  due_date: string | null
  required_for_event: boolean
}

export interface TaskStep {
  command: TaskCommand
  reason: string
}

export interface TaskQuery {
  search: string
  show: TaskShow | ''
  owner: string
  mine: boolean
  archived: boolean
  sort: TaskSort
}

export interface TaskHistoryStep {
  id: string
  kind: TaskChangeKind
  from_state: TaskState | null
  to_state: TaskState | null
  from_owner_name: string | null
  to_owner_name: string | null
  reason: string
  actor_name: string
  occurred_at: string
}

// --- Choices for the forms

export type PlaceKind = 'EVENT' | 'SCHOOL' | 'RETREAT_SESSION'

export interface Place {
  id: string
  name: string
}

export interface PlaceList {
  places: Place[]
  /** There are places this list leaves out. */
  isPartial: boolean
}

export interface MemberChoice {
  id: string
  name: string
  status: MemberStatus
}

export interface MemberChoices {
  members: MemberChoice[]
  /** More members match than are listed. */
  isPartial: boolean
}

// --- The port the hooks work through

export interface WriteOptions {
  /** Sent again unchanged when the same change is retried, so it is applied once. */
  key: string
}

export interface ChangeOptions extends WriteOptions {
  /** The version the person was looking at. */
  version: number
}

export interface TeamsApi {
  getSummary: (signal?: AbortSignal) => Promise<TeamSummary>

  getMyMember: (signal?: AbortSignal) => Promise<TeamMember | null>
  listMembers: (query: MemberQuery, cursor: string | null, signal?: AbortSignal) => Promise<CursorPage<TeamMember>>
  getMember: (id: string, signal?: AbortSignal) => Promise<TeamMember>
  createMember: (input: MemberInput, options: WriteOptions) => Promise<TeamMember>
  updateMember: (id: string, changes: Partial<MemberInput>, options: ChangeOptions) => Promise<TeamMember>
  archiveMember: (id: string, reason: string, options: ChangeOptions) => Promise<TeamMember>
  restoreMember: (id: string, options: ChangeOptions) => Promise<TeamMember>
  deleteMember: (id: string, options: ChangeOptions) => Promise<void>
  linkAccount: (id: string, userId: string, options: ChangeOptions) => Promise<TeamMember>
  unlinkAccount: (id: string, options: ChangeOptions) => Promise<TeamMember>

  listDuties: (query: DutyQuery, cursor: string | null, signal?: AbortSignal) => Promise<CursorPage<Duty>>
  getDuty: (id: string, signal?: AbortSignal) => Promise<Duty>
  createDuty: (input: DutyInput, options: WriteOptions) => Promise<Duty>
  updateDuty: (id: string, changes: Partial<DutyChanges>, options: ChangeOptions) => Promise<Duty>
  handOverDuty: (id: string, input: HandoverInput, options: ChangeOptions) => Promise<HandoverReceipt>

  listTasks: (query: TaskQuery, cursor: string | null, signal?: AbortSignal) => Promise<CursorPage<Task>>
  getTask: (id: string, signal?: AbortSignal) => Promise<Task>
  listTaskHistory: (id: string, cursor: string | null, signal?: AbortSignal) => Promise<CursorPage<TaskHistoryStep>>
  createTask: (input: TaskInput, options: WriteOptions) => Promise<Task>
  updateTask: (id: string, changes: Partial<TaskInput>, options: ChangeOptions) => Promise<Task>
  moveTask: (id: string, step: TaskStep, options: ChangeOptions) => Promise<Task>
  archiveTask: (id: string, reason: string, options: ChangeOptions) => Promise<Task>
  restoreTask: (id: string, options: ChangeOptions) => Promise<Task>

  /** The first members matching the search who can be given work. Each one read counts towards the viewer's reading budget. */
  listMemberChoices: (search: string, signal?: AbortSignal) => Promise<MemberChoices>
  /** The events, schools or sessions of an event that a duty or task can be filed under. */
  listPlaces: (kind: PlaceKind, eventId: string | null, signal?: AbortSignal) => Promise<PlaceList>
}
