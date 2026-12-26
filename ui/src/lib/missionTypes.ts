import type {
  ApprovalCategory,
  ApprovalOutcome,
  Attendance,
  EventPhase,
  EventType,
  LogisticsCategory,
  LogisticsState,
  PrimaryGroup,
  RetreatDayState,
  Rsvp,
  SchoolConfirmation,
} from '@/features/missions/model/enums'

export type {
  ApprovalCategory,
  ApprovalOutcome,
  Attendance,
  EventPhase,
  EventType,
  LogisticsCategory,
  LogisticsState,
  PrimaryGroup,
  Readiness,
  RetreatDayState,
  Rsvp,
  SchoolConfirmation,
} from '@/features/missions/model/enums'

export type TaskState = 'TODO' | 'IN_PROGRESS' | 'BLOCKED' | 'DONE' | 'CANCELLED'
export type DutyType =
  | 'LEADERSHIP'
  | 'PSS'
  | 'MENTORING'
  | 'SCHOOL_COMMUNICATION'
  | 'ENGAGEMENT'
  | 'WEBSITE'
  | 'RETREAT_FACILITATOR'
  | 'TRANSPORT'
export type DutyScope = { kind: 'ORGANIZATION' } | { kind: 'EVENT'; eventId: string } | { kind: 'SCHOOL'; schoolName: string }

export interface TeamMember {
  id: string
  name: string
  graduateId: string | null
  userId: string | null
  activeUntil: string | null
}

export interface DutyAssignment {
  id: string
  memberId: string
  duty: DutyType
  scope: DutyScope
  from: string | null
  until: string | null
  handoverToId: string | null
}

export interface Task {
  id: string
  title: string
  description: string
  ownerId: string
  collaboratorIds: string[]
  eventId: string | null
  graduateId: string | null
  due: string | null
  completedAt: string | null
  requiredForEvent: boolean
  state: TaskState
}

import type { EditStamp } from './mockStore'

export type { EditStamp }

export interface Participant {
  memberId: string
  group: PrimaryGroup
  rsvp: Rsvp
  attendance: Attendance
}

export interface Activity {
  id: string
  type: Exclude<EventType, 'MISSION_TRIP'>
  title: string
  required: boolean
  phase: EventPhase
  date: string | null
}

export interface SchoolVisit {
  id: string
  schoolName: string
  contactMemberId: string
  confirmation: SchoolConfirmation
  confirmationReference: string | null
  date: string | null
  phase: EventPhase
  plannedCount: number | null
  actualCount: number | null
}

export interface RetreatSession {
  id: string
  title: string
  objective: string
  start: string | null
  end: string | null
  ownerId: string
  version: number
}

export interface SchoolDayCount {
  schoolName: string
  planned: number | null
  actual: number | null
  custodianId: string
  rosterReference: string | null
}

export interface ScheduleChange {
  at: string
  subject: string
  from: string | null
  to: string | null
}

export interface RetreatDay {
  dayNumber: 1 | 2 | 3
  localDate: string | null
  venue: string
  state: RetreatDayState
  sessions: RetreatSession[]
  attendance: Record<string, Attendance>
  schoolCounts: SchoolDayCount[]
}

export interface LogisticsItem {
  id: string
  category: LogisticsCategory
  label: string
  required: number | null
  confirmed: number | null
  unit: string
  responsibleId: string
  state: LogisticsState
  estimate: { amount: number; currency: string } | null
}

export interface PlanApproval {
  id: string
  category: ApprovalCategory
  outcome: ApprovalOutcome
  revision: number
  actorId: string
  at: string
}

export interface EventSchedule {
  localDate: string | null
  localTime: string | null
  timezone: string | null
}

export interface EventRecord {
  id: string
  type: EventType
  title: string
  edition: string | null
  ownerId: string
  phase: EventPhase
  schedule: EventSchedule
  venue: string | null
  actualDate: string | null
  outcome: string | null
  edited: EditStamp
  participants: Participant[]
}

export interface MissionTrip {
  id: string
  title: string
  occurrenceCode: string
  cycleLabel: string
  plannedArrival: string | null
  plannedDeparture: string | null
  usLiaisonId: string
  kenyaCoordinatorId: string
  programmeRevision: number
  phase: EventPhase
  venue: string
  edited: EditStamp
  participants: Participant[]
  activities: Activity[]
  schoolVisits: SchoolVisit[]
  retreat: RetreatDay[]
  logistics: LogisticsItem[]
  approvals: PlanApproval[]
  scheduleHistory?: ScheduleChange[]
}
