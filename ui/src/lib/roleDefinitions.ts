import type { Page } from './beneficiaryList'

export const roleAreas = [
  'Leadership',
  'Records',
  'Scholarships',
  'Schools and events',
  'Mentoring',
  'Public content',
  'Mission trips',
  'Committees',
  'Donors',
  'Access and operations',
] as const
export type RoleArea = (typeof roleAreas)[number]

export interface RoleDefinition {
  id: string
  name: string
  area: RoleArea
  permittedWork: string
  scope: string
}

export interface RoleDefinitionFilters {
  search: string
  area: RoleArea | 'all'
}

export const defaultRoleDefinitionFilters: RoleDefinitionFilters = { search: '', area: 'all' }

export const accessRules = [
  'Every request is checked for its action, the active scope and the sensitivity of the data, including counts, search, exports, downloads and jobs.',
  'Programme scope covers child activities only through an explicit include-descendants grant. An assignment to one visit, day or session grants nothing on sibling activities or the US visitor roster.',
  'Holding several roles never overrides separation of duties.',
  'A named duty creates no grant and no account. A team member can exist without a login.',
  'Bulk export, restricted evidence, publication approval, import commit, retention execution and role assignment are each a separate permission.',
  'Every access change needs officer authorization, a reason and an audit entry, and it revokes the person’s sessions.',
] as const

const definitions = [
  {
    id: 'leadership-coordinator',
    name: 'Leadership coordinator',
    area: 'Leadership',
    permittedWork: 'Operational dashboards, duties, tasks and event summaries. Fund pools, and preparing or approving entries in the general ledger.',
    scope: 'No raw evidence, private mentoring notes or bulk export by default.',
  },
  {
    id: 'records-steward',
    name: 'Records steward',
    area: 'Records',
    permittedWork: 'Graduate core records, courses, academic history and import approval.',
    scope: 'Approved directory scope. No automatic final scholarship authority.',
  },
  {
    id: 'scholarship-coordinator',
    name: 'Scholarship coordinator',
    area: 'Scholarships',
    permittedWork: 'Cycle setup, case entry, assignments and award administration.',
    scope: 'Programme or cycle. Final approval is granted separately.',
  },
  {
    id: 'scholarship-reviewer',
    name: 'Scholarship reviewer',
    area: 'Scholarships',
    permittedWork: 'Assigned cases and their own recommendations.',
    scope: 'Needs an explicit active assignment as well as the permission.',
  },
  {
    id: 'scholarship-approver',
    name: 'Scholarship approver',
    area: 'Scholarships',
    permittedWork: 'Decision-ready cases and effective decisions.',
    scope: 'Cannot finalize a current revision they reviewed.',
  },
  {
    id: 'school-liaison',
    name: 'School liaison',
    area: 'Schools and events',
    permittedWork: 'A minimal former-student list and school communication.',
    scope: 'Assigned school IDs only.',
  },
  {
    id: 'event-coordinator',
    name: 'Event coordinator',
    area: 'Schools and events',
    permittedWork: 'Necessary roster contacts, attendance, volunteer roles and tasks.',
    scope: 'Assigned event IDs. No scholarship evidence.',
  },
  {
    id: 'mentor-survey-coordinator',
    name: 'Mentor or survey coordinator',
    area: 'Mentoring',
    permittedWork: 'Follow-up of assigned graduates and survey completion.',
    scope: 'No other mentors’ confidential narratives.',
  },
  {
    id: 'content-editor',
    name: 'Content editor',
    area: 'Public content',
    permittedWork: 'Public drafts and approved media references.',
    scope: 'No general query of the private directory.',
  },
  {
    id: 'content-approver',
    name: 'Content approver',
    area: 'Public content',
    permittedWork: 'Independent approval of public content.',
    scope: 'Cannot approve a bundle they edited.',
  },
  {
    id: 'access-administrator',
    name: 'Access administrator',
    area: 'Access and operations',
    permittedWork: 'Invite and disable accounts, and carry out approved grants.',
    scope: 'No business data by default. Cannot approve their own elevation.',
  },
  {
    id: 'technical-operator',
    name: 'Technical operator',
    area: 'Access and operations',
    permittedWork: 'Deploy, monitor, back up and recover.',
    scope: 'Infrastructure access remains a matter of trust. No routine grant to application business data.',
  },
  {
    id: 'mission-coordinator',
    name: 'Mission coordinator',
    area: 'Mission trips',
    permittedWork: 'The annual programme, its required child activities, the approved adult team and logistics.',
    scope: 'Needs an explicit programme action grant. Child activities are included only when approved. No scholarship access.',
  },
  {
    id: 'us-board-liaison',
    name: 'US board liaison',
    area: 'Mission trips',
    permittedWork: 'The necessary visiting-board roster and agreed arrival and departure coordination. With access to the whole organization, reading the general ledger.',
    scope: 'Assigned trip, or the whole organization for the ledger, which names the staff behind each entry. No general graduate contacts or private scholarship records.',
  },
  {
    id: 'retreat-coordinator',
    name: 'Retreat coordinator',
    area: 'Mission trips',
    permittedWork: 'The three-day agenda, adult facilitators, school-level counts and readiness.',
    scope: 'Assigned retreat, days and sessions. The child roster stays in the approved restricted process.',
  },
  {
    id: 'graduate-facilitator',
    name: 'Selected graduate facilitator',
    area: 'Mission trips',
    permittedWork: 'Their own assigned sessions, duties and the operational information those need.',
    scope: 'May have no login. Any staff account is board-approved, time-limited and scoped, with no right to edit their own graduate record.',
  },
  {
    id: 'safeguarding-focal-point',
    name: 'Safeguarding focal point',
    area: 'Mission trips',
    permittedWork: 'Readiness signoff and routing to the approved confidential procedures.',
    scope: 'A separate appointment and permission. No general-purpose case narratives in the portal.',
  },
  {
    id: 'system-admin',
    name: 'System Admin',
    area: 'Access and operations',
    permittedWork: 'Full administrative oversight across all sections, approvals, and configuration.',
    scope: 'Organisation-wide administrative access with audit logging.',
  },
  {
    id: 'mission-team-member',
    name: 'Mission team member',
    area: 'Mission trips',
    permittedWork: 'Assigned mission trip schedules, briefings, and operational logistics.',
    scope: 'Assigned mission trip only; read-only outside assigned tasks.',
  },
  {
    id: 'school-representative',
    name: 'School representative',
    area: 'Schools and events',
    permittedWork: 'Partner school profile and school communications for their own school.',
    scope: 'Assigned partner school only; no access to beneficiary profiles or staff dashboards.',
  },
  {
    id: 'graduate',
    name: 'Graduate',
    area: 'Scholarships',
    permittedWork: 'Self-service surveys, transcript uploads, scholarship applications, awards, and messages.',
    scope: 'Own graduate portal records only.',
  },
  {
    id: 'committee-member',
    name: 'Committee member',
    area: 'Committees',
    permittedWork: 'The motions, votes, visits and shared records of a committee they sit on.',
    scope: 'One committee. Nothing of another committee unless it shares a record.',
  },
  {
    id: 'committee-observer',
    name: 'Committee observer',
    area: 'Committees',
    permittedWork: 'Reading the motions and outcomes of a committee they observe.',
    scope: 'One committee. No vote and no changes.',
  },
  {
    id: 'finance-officer',
    name: 'Finance officer',
    area: 'Committees',
    permittedWork: 'Committee work as a treasurer, including motions about money. Across the organization: preparing ledger vouchers and closing fiscal periods.',
    scope: 'One committee, or the whole organization for the general ledger. Cannot close a vote on money they put forward or approve a voucher.',
  },
  {
    id: 'finance-approver',
    name: 'Finance approver',
    area: 'Committees',
    permittedWork: 'Committee work as the second person on motions about money. Across the organization: approving ledger vouchers and the closing of fiscal periods.',
    scope: 'One committee, or the whole organization for the general ledger. Never the person who put the motion forward or prepared the voucher.',
  },
  {
    id: 'external-guest',
    name: 'External guest',
    area: 'Committees',
    permittedWork: 'The single records a committee chair pins for them.',
    scope: 'Up to 90 days, and only the pinned records.',
  },
  {
    id: 'guardian-proxy',
    name: 'Guardian proxy',
    area: 'Committees',
    permittedWork: 'Acting for a graduate who is still a minor.',
    scope: 'One graduate. Ends when they give their own consent as an adult.',
  },
  {
    id: 'donor-partner',
    name: 'Donor partner',
    area: 'Donors',
    permittedWork: 'Reading what one donor supports, the figures and reports published to them, and what adults agreed to share. Taking part in conversations staff let them into.',
    scope: 'One donor. Never a record about a person.',
  },
] as const satisfies readonly RoleDefinition[]

export const roleDefinitions = definitions
export type RoleName = (typeof definitions)[number]['name']
export const roleNames = definitions.map((d) => d.name)

function matches(d: RoleDefinition, { search, area }: RoleDefinitionFilters) {
  if (area !== 'all' && d.area !== area) return false
  const q = search.trim().toLowerCase()
  return !q || [d.name, d.permittedWork, d.scope].some((text) => text.toLowerCase().includes(q))
}

export async function fetchRoleDefinitions(filters: RoleDefinitionFilters): Promise<Page<RoleDefinition>> {
  const rows = definitions.filter((d) => matches(d, filters))
  return { rows, total: rows.length }
}
