import type { DraftWords } from '@/lib/records/drafts'
import type {
  EventChanges,
  LogisticsChanges,
  LogisticsItem,
  Mission,
  MissionChanges,
  Participation,
  ParticipantChanges,
  ProgrammeEvent,
  RetreatDay,
  RetreatDayChanges,
  RetreatSession,
  SchoolCount,
  SchoolCountChanges,
  SchoolVisit,
  SessionChanges,
  VisitChanges,
} from '../api/types'
import { label } from './enums'
import { cleanLine } from './validation'

/** Times are kept to the minute. */
export const timeOf = (value: string | null | undefined): string | null => value?.slice(0, 5) ?? null

export const eventDraft = (event: ProgrammeEvent | null): EventChanges => ({
  title: event?.title ?? '',
  edition: event?.edition ?? '',
  owner_id: event?.owner_id ?? null,
  starts_on: event?.starts_on ?? null,
  ends_on: event?.ends_on ?? null,
  local_time: timeOf(event?.local_time),
  time_zone: event?.time_zone ?? 'Africa/Nairobi',
  venue: event?.venue ?? '',
  actual_date: event?.actual_date ?? null,
  outcome: event?.outcome ?? '',
})

export const missionDraft = (trip: Mission | null): MissionChanges => ({
  title: trip?.title ?? '',
  cycle_label: trip?.cycle_label ?? '',
  owner_id: trip?.owner_id ?? null,
  us_liaison_id: trip?.us_liaison_id ?? null,
  kenya_coordinator_id: trip?.kenya_coordinator_id ?? null,
  starts_on: trip?.starts_on ?? null,
  ends_on: trip?.ends_on ?? null,
  venue: trip?.venue ?? '',
  outcome: trip?.outcome ?? '',
})

export const visitDraft = (visit: SchoolVisit | null): VisitChanges => ({
  title: visit?.title ?? '',
  contact_member_id: visit?.contact_member_id ?? null,
  starts_on: visit?.starts_on ?? null,
  ends_on: visit?.ends_on ?? null,
  local_time: timeOf(visit?.local_time),
  venue: visit?.venue ?? '',
  confirmation: visit?.confirmation ?? 'PENDING',
  confirmation_reference: visit?.confirmation_reference ?? '',
  planned_count: visit?.planned_count ?? null,
  actual_count: visit?.actual_count ?? null,
})

export const participantDraft = (person: Participation | null): ParticipantChanges => ({
  group: person?.group ?? 'OTHER_ADULT',
  rsvp: person?.rsvp ?? 'NOT_CONTACTED',
  attendance: person?.attendance ?? 'NOT_RECORDED',
})

export const dayDraft = (day: RetreatDay | null): RetreatDayChanges => ({ venue: day?.venue ?? '', state: day?.state ?? 'PLANNED' })

export const sessionDraft = (session: RetreatSession | null): SessionChanges => ({
  title: session?.title ?? '',
  objective: session?.objective ?? '',
  start_time: timeOf(session?.start_time),
  end_time: timeOf(session?.end_time),
  owner_id: session?.owner_id ?? null,
  state: session?.state ?? 'PLANNED',
})

export const logisticsDraft = (item: LogisticsItem | null): LogisticsChanges => ({
  category: item?.category ?? 'TRANSPORT',
  label: item?.label ?? '',
  required_quantity: item?.required_quantity ?? null,
  confirmed_quantity: item?.confirmed_quantity ?? null,
  unit: item?.unit ?? '',
  responsible_id: item?.responsible_id ?? null,
  state: item?.state ?? 'DRAFT',
})

export const countDraft = (count: SchoolCount | null): SchoolCountChanges => ({
  planned_count: count?.planned_count ?? null,
  actual_count: count?.actual_count ?? null,
  custodian_id: count?.custodian_id ?? null,
  roster_reference: count?.roster_reference ?? '',
})

const LINES: ReadonlySet<string> = new Set(['title', 'edition', 'cycle_label', 'venue', 'label', 'unit', 'confirmation_reference', 'roster_reference'])

/** The draft as it is saved: single lines lose doubled spaces, longer text only the space around it. */
export const cleaned = <T extends object>(draft: T): T =>
  Object.fromEntries(
    Object.entries(draft).map(([name, value]) => [name, typeof value === 'string' ? (LINES.has(name) ? cleanLine(value) : value.trim()) : value]),
  ) as T

export const fieldLabels = {
  title: 'Title',
  edition: 'Edition',
  occurrence_code: 'Occurrence code',
  cycle_label: 'Cycle',
  type: 'Type',
  parent_event_id: 'Part of',
  owner_id: 'Owner',
  us_liaison_id: 'US liaison',
  kenya_coordinator_id: 'Kenya coordinator',
  contact_member_id: 'Our contact for the visit',
  custodian_id: 'Adult who keeps the school’s list',
  responsible_id: 'Responsible',
  starts_on: 'First day',
  ends_on: 'Last day',
  local_time: 'Start time',
  time_zone: 'Time zone',
  venue: 'Venue',
  actual_date: 'Actual date',
  outcome: 'Outcome',
  group: 'Group',
  rsvp: 'RSVP',
  attendance: 'Attendance',
  confirmation: 'Confirmation',
  confirmation_reference: 'Confirmation reference',
  planned_count: 'Planned students',
  actual_count: 'Actual students',
  roster_reference: 'Roster reference',
  state: 'State',
  objective: 'Objective',
  start_time: 'Starts',
  end_time: 'Ends',
  category: 'Category',
  label: 'Item',
  required_quantity: 'Needed',
  confirmed_quantity: 'Confirmed',
  unit: 'Unit',
} as const

const CODES: ReadonlySet<string> = new Set(['group', 'rsvp', 'attendance', 'confirmation', 'state', 'category'])

export const draftWords: DraftWords = {
  labels: fieldLabels,
  pairs: [
    ['starts_on', 'ends_on'],
    ['start_time', 'end_time'],
  ],
  inWords: (name, value) => (CODES.has(name) && typeof value === 'string' ? label(value) : null),
}
