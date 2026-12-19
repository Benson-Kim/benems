export type EventPhase = 'DRAFT' | 'PLANNED' | 'CONFIRMED' | 'IN_PROGRESS' | 'COMPLETED' | 'CANCELLED'
export type EventType = 'MISSION_TRIP' | 'SCHOOL_VISIT' | 'RETREAT' | 'GND' | 'GRADUATE_CHARITY' | 'HARAMBEE' | 'OTHER'
export type Readiness = 'READY' | 'REVIEW_REQUIRED' | 'BLOCKED' | 'CANCELLED'
export type PrimaryGroup = 'US_BOARD' | 'GRAD_LEADER' | 'GRADUATE_ATTENDEE' | 'OTHER_ADULT'
export type Rsvp = 'NOT_CONTACTED' | 'INVITED' | 'CONFIRMED' | 'DECLINED' | 'UNKNOWN'
export type Attendance = 'NOT_RECORDED' | 'ATTENDED' | 'ABSENT' | 'EXCUSED'
export type SchoolConfirmation = 'PENDING' | 'CONFIRMED' | 'DECLINED'
export type RetreatDayState = 'PLANNED' | 'IN_PROGRESS' | 'COMPLETED' | 'CANCELLED'
export type LogisticsCategory = 'TRANSPORT' | 'VENUE' | 'MEALS' | 'MATERIALS' | 'OTHER'
export type TaskState = 'TODO' | 'IN_PROGRESS' | 'BLOCKED' | 'DONE' | 'CANCELLED'
export type ApprovalCategory = 'OPERATIONS' | 'SCHOOL_PERMISSION' | 'SAFEGUARDING'
export type ApprovalOutcome = 'APPROVED' | 'REJECTED' | 'WITHDRAWN'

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
  status: TaskState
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
