import type {
  DayAttendance,
  LogisticsItem,
  Mission,
  OperationsPack,
  ProgrammeEvent,
  RetreatDay,
  RetreatSession,
  SchoolCount,
  SchoolVisit,
  VolunteerAssignment,
} from './api/types'

export const anEvent = (change: Partial<ProgrammeEvent> = {}): ProgrammeEvent => ({
  id: 'event-1',
  version: 3,
  type: 'OTHER',
  title: 'Alumni day',
  edition: '',
  parent_event_id: null,
  owner_id: null,
  owner_name: '',
  phase: 'DRAFT',
  starts_on: '2028-07-03',
  ends_on: '2028-07-14',
  local_time: null,
  time_zone: 'Africa/Nairobi',
  venue: 'Nairobi',
  actual_date: null,
  outcome: '',
  can_edit: true,
  can_record: true,
  allowed_commands: ['PLAN', 'CANCEL'],
  archived_at: null,
  archive_reason: '',
  created_at: '2027-09-01T08:00:00Z',
  updated_at: '2027-09-01T08:00:00Z',
  ...change,
})

export const aMission = (change: Partial<Mission> = {}): Mission => ({
  ...anEvent({ id: 'mission-1', type: 'MISSION_TRIP', title: 'Mission trip 2028', version: 7 }),
  occurrence_code: 'MT-2028',
  cycle_label: '2028 cycle',
  cycle_year: 2028,
  us_liaison_id: null,
  us_liaison_name: '',
  kenya_coordinator_id: 'member-1',
  kenya_coordinator_name: 'Amani Test',
  programme_revision: 4,
  plan: {
    readiness: 'REVIEW_REQUIRED',
    unmet: ['SESSIONS_MISSING', 'SAFEGUARDING_APPROVAL'],
    approvals: (['OPERATIONS', 'SCHOOL_PERMISSION', 'SAFEGUARDING'] as const).map((category) => ({ category, current: null, previous: null, can_decide: true })),
    retreat_id: 'retreat-1',
  },
  can_reschedule: true,
  can_plan_counts: true,
  can_export: true,
  ...change,
})

export const aVisit = (change: Partial<SchoolVisit> = {}): SchoolVisit => ({
  ...anEvent({ id: 'visit-1', type: 'SCHOOL_VISIT', title: 'Visit', parent_event_id: 'mission-1', starts_on: '2028-07-05', ends_on: '2028-07-05', version: 2 }),
  school_id: 'school-1',
  school_name: 'Kaaga Boys',
  contact_member_id: null,
  contact_name: '',
  confirmation: 'PENDING',
  confirmation_reference: '',
  planned_count: 40,
  actual_count: null,
  can_plan_counts: true,
  ...change,
})

const retreat = { id: 'retreat-1', title: 'Retreat', phase: 'PLANNED' as const, starts_on: '2028-07-08', ends_on: '2028-07-10' }

export const aDay = (number = 1, change: Partial<RetreatDay> = {}): RetreatDay => ({
  id: `day-${number}`,
  version: number,
  retreat,
  day_number: number,
  local_date: `2028-07-${String(7 + number).padStart(2, '0')}`,
  venue: 'Hall',
  state: 'PLANNED',
  can_edit: true,
  can_record: true,
  can_plan_counts: true,
  ...change,
})

export const aSession = (change: Partial<RetreatSession> = {}): RetreatSession => ({
  id: 'session-1',
  version: 5,
  retreat,
  day: { id: 'day-1', day_number: 1, local_date: '2028-07-08', venue: 'Hall', state: 'PLANNED' },
  title: 'Opening',
  objective: '',
  start_time: '09:00:00',
  end_time: '10:30:00',
  owner_id: null,
  owner_name: '',
  state: 'PLANNED',
  can_edit: true,
  ...change,
})

export const anAttendance = (change: Partial<DayAttendance> = {}): DayAttendance => ({
  participation_id: 'person-1',
  member_id: 'member-1',
  member_name: 'Amani Test',
  group: 'OTHER_ADULT',
  attendance: 'NOT_RECORDED',
  version: null,
  ...change,
})

export const aCount = (change: Partial<SchoolCount> = {}): SchoolCount => ({
  id: 'count-1',
  version: 2,
  day_id: 'day-1',
  school_id: 'school-1',
  school_name: 'Kaaga Boys',
  planned_count: 40,
  actual_count: null,
  custodian_id: null,
  custodian_name: '',
  roster_reference: '',
  ...change,
})

export const anItem = (change: Partial<LogisticsItem> = {}): LogisticsItem => ({
  id: 'item-1',
  version: 2,
  event_id: 'mission-1',
  category: 'TRANSPORT',
  label: 'Bus',
  required_quantity: 2,
  confirmed_quantity: null,
  unit: 'buses',
  responsible_id: null,
  responsible_name: '',
  state: 'REQUESTED',
  ...change,
})

export const aBooking = (change: Partial<VolunteerAssignment> = {}): VolunteerAssignment => ({
  id: 'booking-1',
  version: 6,
  event_id: 'retreat-1',
  day_id: 'day-1',
  session_id: 'session-1',
  place: 'Opening',
  member_id: 'member-1',
  member_name: 'Amani Test',
  role: 'FACILITATOR',
  exclusive: true,
  status: 'PROPOSED',
  starts_at: '2028-07-08T06:00:00Z',
  ends_at: '2028-07-08T07:30:00Z',
  buffer_before: 30,
  buffer_after: 15,
  can_edit: true,
  ...change,
})

export const aPack = (change: Partial<OperationsPack> = {}): OperationsPack => ({
  id: 'pack-1',
  event_id: 'mission-1',
  purpose: 'Printed for the drivers',
  programme_revision: 4,
  created_at: '2028-06-01T08:00:00Z',
  expires_at: '2028-06-02T08:00:00Z',
  revoked_at: null,
  download_count: 0,
  is_open: true,
  ...change,
})
