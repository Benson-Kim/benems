import type { ChangeOptions, CursorPage, WriteOptions } from '@/lib/records/types'
import type {
  ApprovalCategory,
  ApprovalOutcome,
  AssignmentStatus,
  Attendance,
  EventPhase,
  EventType,
  Gate,
  LogisticsCategory,
  LogisticsState,
  PhaseCommand,
  PrimaryGroup,
  Readiness,
  RetreatDayState,
  Rsvp,
  ScheduleField,
  ScheduleSubject,
  SchoolConfirmation,
  SessionState,
  VolunteerRole,
} from '../model/enums'

export type { ChangeOptions, CursorPage, WriteOptions }

// --- Events

/** The fields every event has, whichever kind it is. */
export interface EventFields {
  title: string
  edition: string
  owner_id: string | null
  starts_on: string | null
  ends_on: string | null
  local_time: string | null
  time_zone: string
  venue: string
}

export interface ProgrammeEvent extends EventFields {
  id: string
  version: number
  type: EventType
  parent_event_id: string | null
  owner_name: string
  phase: EventPhase
  actual_date: string | null
  outcome: string
  can_edit: boolean
  can_record: boolean
  allowed_commands: PhaseCommand[]
  /** The last day of a trip under way, for somebody who can complete it then but not yet. */
  completable_from: string | null
  archived_at: string | null
  archive_reason: string
  created_at: string
  updated_at: string
}

export interface EventInput extends EventFields {
  type: EventType
  parent_event_id: string | null
}

export interface EventChanges extends EventFields {
  actual_date: string | null
  outcome: string
}

export interface EventQuery {
  search: string
  type: EventType | ''
  phase: EventPhase | ''
  archived: boolean
  /** Only the parts of this mission trip. */
  parent: string
}

// --- People on an event

export interface Participation {
  id: string
  version: number
  event_id: string
  member_id: string
  member_name: string
  group: PrimaryGroup
  rsvp: Rsvp
  attendance: Attendance
}

export interface ParticipantInput {
  member_id: string
  group: PrimaryGroup
  rsvp: Rsvp
}

export interface ParticipantChanges {
  group: PrimaryGroup
  rsvp: Rsvp
  attendance: Attendance
}

export interface VolunteerAssignment {
  id: string
  version: number
  event_id: string
  day_id: string | null
  session_id: string | null
  place: string
  member_id: string
  member_name: string
  role: VolunteerRole
  exclusive: boolean
  status: AssignmentStatus
  starts_at: string
  ends_at: string
  buffer_before: number
  buffer_after: number
  can_edit: boolean
}

export interface AssignmentInput {
  member_id: string
  role: VolunteerRole
  exclusive: boolean
  day_id: string | null
  session_id: string | null
  starts_at: string | null
  ends_at: string | null
  buffer_before: number
  buffer_after: number
}

// --- Logistics

export interface LogisticsItem {
  id: string
  version: number
  event_id: string
  category: LogisticsCategory
  label: string
  required_quantity: number | null
  confirmed_quantity: number | null
  unit: string
  responsible_id: string | null
  responsible_name: string
  state: LogisticsState
}

export interface LogisticsInput {
  category: LogisticsCategory
  label: string
  required_quantity: number | null
  unit: string
  responsible_id: string | null
}

export interface LogisticsChanges extends LogisticsInput {
  confirmed_quantity: number | null
  state: LogisticsState
}

// --- Mission trips

export interface MissionSummary extends ProgrammeEvent {
  occurrence_code: string
  cycle_label: string
  cycle_year: number
  us_liaison_id: string | null
  us_liaison_name: string
  kenya_coordinator_id: string | null
  kenya_coordinator_name: string
  programme_revision: number
}

export interface PlanDecision {
  id: string
  category: ApprovalCategory
  outcome: ApprovalOutcome
  programme_revision: number
  decided_by_id: string | null
  decided_at: string
}

export interface ApprovalStatus {
  category: ApprovalCategory
  /** The latest decision about the plan as it stands. */
  current: PlanDecision | null
  /** The latest decision about an earlier plan. */
  previous: PlanDecision | null
  can_decide: boolean
}

export interface MissionPlan {
  readiness: Readiness
  unmet: Gate[]
  approvals: ApprovalStatus[]
  retreat_id: string | null
}

export interface Mission extends MissionSummary {
  /** Null for someone who sees the trip but not its activities. */
  plan: MissionPlan | null
  can_reschedule: boolean
  can_plan_counts: boolean
  can_export: boolean
}

export interface MissionInput {
  title: string
  occurrence_code: string
  cycle_label: string
  cycle_year: number
  owner_id: string | null
  us_liaison_id: string | null
  kenya_coordinator_id: string | null
  starts_on: string | null
  ends_on: string | null
  venue: string
}

export interface MissionChanges extends Omit<MissionInput, 'occurrence_code' | 'cycle_year'> {
  outcome: string
}

export interface MissionQuery {
  search: string
  phase: EventPhase | ''
  archived: boolean
}

export type ScheduleMove =
  | { kind: 'EVENT'; id: string; version: number; starts_on?: string | null; ends_on?: string | null }
  | { kind: 'RETREAT_DAY'; id: string; version: number; local_date: string | null }
  | { kind: 'RETREAT_SESSION'; id: string; version: number; start_time?: string | null; end_time?: string | null }

export type RescheduleInput = { shift_days: number } | { changes: ScheduleMove[] }

export interface ScheduleChange {
  id: string
  programme_revision: number
  subject_kind: ScheduleSubject
  subject_id: string
  field: ScheduleField
  from_value: string
  to_value: string
  changed_by_id: string | null
  changed_at: string
}

export interface OperationsPack {
  id: string
  event_id: string
  purpose: string
  programme_revision: number
  created_at: string
  expires_at: string
  revoked_at: string | null
  download_count: number
  is_open: boolean
}

// --- School visits

export interface SchoolOption {
  id: string
  name: string
}

export interface SchoolVisit extends ProgrammeEvent {
  school_id: string
  school_name: string
  contact_member_id: string | null
  contact_name: string
  confirmation: SchoolConfirmation
  confirmation_reference: string
  planned_count: number | null
  actual_count: number | null
  can_plan_counts: boolean
}

export interface VisitInput {
  school_id: string
  title: string
  contact_member_id: string | null
  visit_date: string | null
  local_time: string | null
  venue: string
  planned_count: number | null
}

export interface VisitChanges {
  title: string
  contact_member_id: string | null
  starts_on: string | null
  ends_on: string | null
  local_time: string | null
  venue: string
  confirmation: SchoolConfirmation
  confirmation_reference: string
  planned_count: number | null
  actual_count: number | null
}

// --- The retreat

export interface RetreatInput {
  title: string
  first_date: string | null
  venue: string
  owner_id: string | null
}

export interface RetreatHeading {
  id: string
  title: string
  phase: EventPhase
  starts_on: string | null
  ends_on: string | null
}

export interface RetreatDay {
  id: string
  version: number
  retreat: RetreatHeading
  day_number: number
  local_date: string | null
  venue: string
  state: RetreatDayState
  can_edit: boolean
  can_record: boolean
  can_plan_counts: boolean
}

export interface RetreatDayChanges {
  venue: string
  state: RetreatDayState
}

export interface RetreatSession {
  id: string
  version: number
  retreat: RetreatHeading
  day: { id: string; day_number: number; local_date: string | null; venue: string; state: RetreatDayState }
  title: string
  objective: string
  start_time: string | null
  end_time: string | null
  owner_id: string | null
  owner_name: string
  state: SessionState
  can_edit: boolean
}

export interface SessionInput {
  title: string
  objective: string
  start_time: string | null
  end_time: string | null
  owner_id: string | null
}

export interface SessionChanges extends SessionInput {
  state: SessionState
}

export interface DayAttendance {
  participation_id: string
  member_id: string
  member_name: string
  group: PrimaryGroup
  attendance: Attendance
  /** Null until somebody has recorded anything for this person on this day. */
  version: number | null
}

export interface AttendanceEntry {
  participation_id: string
  attendance: Attendance
  version: number | null
}

/** Pupils are counted for each school. Nothing here can describe one. */
export interface SchoolCount {
  id: string
  version: number
  day_id: string
  school_id: string
  school_name: string
  planned_count: number | null
  actual_count: number | null
  custodian_id: string | null
  custodian_name: string
  roster_reference: string
}

export interface SchoolCountInput {
  school_id: string
  planned_count: number | null
  custodian_id: string | null
  roster_reference: string
}

export interface SchoolCountChanges extends Omit<SchoolCountInput, 'school_id'> {
  actual_count: number | null
}

/** A retreat day or session that somebody was given access to on its own. */
export interface GrantedPlace {
  kind: 'RETREAT_DAY' | 'RETREAT_SESSION'
  id: string
  name: string
}

type Read<T> = (id: string, signal?: AbortSignal) => Promise<T>
type ReadPage<T> = (id: string, cursor: string | null, signal?: AbortSignal) => Promise<CursorPage<T>>
type Change<T, Changes> = (id: string, changes: Partial<Changes>, options: ChangeOptions) => Promise<T>

export interface MissionsApi {
  listEvents: (query: EventQuery, cursor: string | null, signal?: AbortSignal) => Promise<CursorPage<ProgrammeEvent>>
  getEvent: Read<ProgrammeEvent>
  createEvent: (input: EventInput, options: WriteOptions) => Promise<ProgrammeEvent>
  updateEvent: Change<ProgrammeEvent, EventChanges>
  moveEvent: (id: string, command: PhaseCommand, options: ChangeOptions) => Promise<ProgrammeEvent>
  archiveEvent: (id: string, reason: string, options: ChangeOptions) => Promise<ProgrammeEvent>
  restoreEvent: (id: string, options: ChangeOptions) => Promise<ProgrammeEvent>

  listParticipants: ReadPage<Participation>
  addParticipant: (eventId: string, input: ParticipantInput, options: WriteOptions) => Promise<Participation>
  updateParticipant: (row: Pick<Participation, 'id' | 'event_id'>, changes: Partial<ParticipantChanges>, options: ChangeOptions) => Promise<Participation>

  listAssignments: (eventId: string, dayId: string | null, cursor: string | null, signal?: AbortSignal) => Promise<CursorPage<VolunteerAssignment>>
  proposeVolunteer: (eventId: string, input: AssignmentInput, options: WriteOptions) => Promise<VolunteerAssignment>
  confirmVolunteer: (id: string, options: ChangeOptions) => Promise<VolunteerAssignment>
  releaseVolunteer: (id: string, options: ChangeOptions) => Promise<VolunteerAssignment>

  listLogistics: ReadPage<LogisticsItem>
  addLogistics: (eventId: string, input: LogisticsInput, options: WriteOptions) => Promise<LogisticsItem>
  updateLogistics: (row: Pick<LogisticsItem, 'id' | 'event_id'>, changes: Partial<LogisticsChanges>, options: ChangeOptions) => Promise<LogisticsItem>

  listMissions: (query: MissionQuery, cursor: string | null, signal?: AbortSignal) => Promise<CursorPage<MissionSummary>>
  getMission: Read<Mission>
  createMission: (input: MissionInput, options: WriteOptions) => Promise<Mission>
  updateMission: Change<Mission, MissionChanges>
  reschedule: (id: string, input: RescheduleInput, options: ChangeOptions) => Promise<Mission>
  listScheduleChanges: ReadPage<ScheduleChange>
  listDecisions: ReadPage<PlanDecision>
  decidePlan: (id: string, decision: { category: ApprovalCategory; outcome: ApprovalOutcome }, options: ChangeOptions) => Promise<PlanDecision>

  listPacks: ReadPage<OperationsPack>
  preparePack: (id: string, purpose: string, options: WriteOptions) => Promise<OperationsPack>
  downloadPack: (pack: Pick<OperationsPack, 'id' | 'event_id'>) => Promise<Blob>
  withdrawPack: (pack: Pick<OperationsPack, 'id' | 'event_id'>, options: WriteOptions) => Promise<OperationsPack>

  listSchools: (search: string, signal?: AbortSignal) => Promise<CursorPage<SchoolOption>>
  listVisits: ReadPage<SchoolVisit>
  getVisit: Read<SchoolVisit>
  createVisit: (missionId: string, input: VisitInput, options: ChangeOptions) => Promise<SchoolVisit>
  updateVisit: Change<SchoolVisit, VisitChanges>

  createRetreat: (missionId: string, input: RetreatInput, options: ChangeOptions) => Promise<ProgrammeEvent>
  listDays: Read<{ items: RetreatDay[] }>
  getDay: Read<RetreatDay>
  updateDay: Change<RetreatDay, RetreatDayChanges>
  listSessions: Read<{ items: RetreatSession[] }>
  getSession: Read<RetreatSession>
  createSession: (dayId: string, input: SessionInput, options: WriteOptions) => Promise<RetreatSession>
  updateSession: Change<RetreatSession, SessionChanges>
  listAttendance: ReadPage<DayAttendance>
  recordAttendance: (dayId: string, entries: AttendanceEntry[], options: WriteOptions) => Promise<CursorPage<DayAttendance>>
  listCounts: ReadPage<SchoolCount>
  addCount: (dayId: string, input: SchoolCountInput, options: WriteOptions) => Promise<SchoolCount>
  updateCount: (row: Pick<SchoolCount, 'id' | 'day_id'>, changes: Partial<SchoolCountChanges>, options: ChangeOptions) => Promise<SchoolCount>

  listGrantedPlaces: (signal?: AbortSignal) => Promise<GrantedPlace[]>
}
