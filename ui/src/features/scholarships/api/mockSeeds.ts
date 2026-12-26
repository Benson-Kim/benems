import type { ApplicationState, AwardState } from '../model/enums'
import type { CaseRecord, CycleRecord, DemoAward } from './mockRules'

const BEFORE = 'Recorded before BeneMS'
const LEAD = 'Programme Lead'
const CHECKLIST = ['admission_letter', 'fee_statement', 'transcript', 'identity_document', 'personal_statement']

export const cycleSeeds: CycleRecord[] = [
  {
    id: 'PSS-2025',
    version: 1,
    archivedAt: null,
    label: 'PSS 2025',
    state: 'OPEN',
    opens_on: '2025-02-01',
    closes_on: null,
    min_required_reviews: 2,
    required_checklist_keys: CHECKLIST,
    score_visibility_policy: 'blind_until_recommendation_submitted',
    created_at: '2025-01-15T09:00:00Z',
    updated_at: '2025-02-01T09:00:00Z',
  },
  {
    id: 'PSS-2024',
    version: 1,
    archivedAt: null,
    label: 'PSS 2024',
    state: 'CLOSED',
    opens_on: '2024-02-01',
    closes_on: '2024-05-31',
    min_required_reviews: 1,
    required_checklist_keys: CHECKLIST,
    score_visibility_policy: 'blind_until_recommendation_submitted',
    created_at: '2024-01-15T09:00:00Z',
    updated_at: '2024-06-01T09:00:00Z',
  },
]

interface Row {
  id: string
  graduate: string
  course: string
  received: string | null
  state: ApplicationState
  /** How many checklist items have arrived. */
  items: number
  reviewers: number
  reviews: number
  award?: { state: AwardState; start: string | null; end: string | null }
}

const rows: readonly Row[] = [
  { id: 'APP-25-001', graduate: 'KH-0412', course: 'BSc Nursing, Moi University', received: '2025-02-10', state: 'UNDER_REVIEW', items: 5, reviewers: 2, reviews: 1 },
  { id: 'APP-25-002', graduate: 'KH-0388', course: 'BCom, University of Nairobi', received: '2025-02-14', state: 'DECISION_READY', items: 5, reviewers: 2, reviews: 2 },
  { id: 'APP-25-003', graduate: 'KH-0421', course: 'Diploma in Clinical Medicine, KMTC Kisumu', received: '2025-02-20', state: 'NEEDS_INFORMATION', items: 3, reviewers: 1, reviews: 0 },
  { id: 'APP-25-004', graduate: 'KH-0397', course: 'BEd Arts, Kenyatta University', received: '2025-03-02', state: 'SUBMITTED', items: 5, reviewers: 0, reviews: 0 },
  { id: 'APP-25-005', graduate: 'KH-0405', course: 'BSc Computer Science, JKUAT', received: '2025-03-05', state: 'UNDER_REVIEW', items: 5, reviewers: 2, reviews: 0 },
  { id: 'APP-25-006', graduate: 'KH-0379', course: 'Diploma in Electrical Engineering, Kisumu National Polytechnic', received: '2025-03-11', state: 'WITHDRAWN', items: 2, reviewers: 0, reviews: 0 },
  { id: 'APP-25-007', graduate: 'KH-0430', course: 'BSc Agriculture, Egerton University', received: null, state: 'DRAFT', items: 1, reviewers: 0, reviews: 0 },
  { id: 'APP-25-008', graduate: 'KH-0391', course: 'LLB, Moi University', received: '2025-04-02', state: 'SUBMITTED', items: 5, reviewers: 0, reviews: 0 },
  { id: 'APP-24-011', graduate: 'KH-0412', course: 'BSc Nursing, Moi University', received: '2024-03-04', state: 'APPROVED', items: 5, reviewers: 2, reviews: 2, award: { state: 'ACTIVE', start: '2024-09-02', end: '2025-08-29' } },
  { id: 'APP-24-012', graduate: 'KH-0388', course: 'BCom, University of Nairobi', received: '2024-03-06', state: 'APPROVED', items: 5, reviewers: 1, reviews: 1, award: { state: 'ACTIVE', start: '2024-09-02', end: null } },
  { id: 'APP-24-013', graduate: 'KH-0350', course: 'BSc Nursing, Kenyatta University', received: '2024-03-12', state: 'APPROVED', items: 5, reviewers: 2, reviews: 2, award: { state: 'ON_HOLD', start: '2024-09-02', end: '2025-08-29' } },
  { id: 'APP-24-014', graduate: 'KH-0362', course: 'BEd Science, Maseno University', received: '2024-03-15', state: 'DECLINED', items: 5, reviewers: 2, reviews: 2 },
  { id: 'APP-24-015', graduate: 'KH-0344', course: 'Diploma in Nursing, KMTC Nairobi', received: '2024-03-20', state: 'APPROVED', items: 5, reviewers: 1, reviews: 1, award: { state: 'COMPLETED', start: '2024-01-08', end: '2024-12-13' } },
  { id: 'APP-24-016', graduate: 'KH-0371', course: 'BSc Actuarial Science, Strathmore University', received: '2024-04-01', state: 'APPROVED', items: 5, reviewers: 2, reviews: 2, award: { state: 'PENDING_ACTIVATION', start: null, end: null } },
]

const REACHED: Record<AwardState, readonly AwardState[]> = {
  PENDING_ACTIVATION: ['PENDING_ACTIVATION'],
  ACTIVE: ['PENDING_ACTIVATION', 'ACTIVE'],
  ON_HOLD: ['PENDING_ACTIVATION', 'ACTIVE', 'ON_HOLD'],
  COMPLETED: ['PENDING_ACTIVATION', 'ACTIVE', 'COMPLETED'],
  CANCELLED: ['PENDING_ACTIVATION', 'CANCELLED'],
}
const STEP = { PENDING_ACTIVATION: 'CREATE', ACTIVE: 'ACTIVATE', ON_HOLD: 'HOLD', COMPLETED: 'COMPLETE', CANCELLED: 'CANCEL' } as const

function awardOf(row: Row, at: string): DemoAward | null {
  if (!row.award) return null
  const { state, start, end } = row.award
  const path = REACHED[state]
  return {
    id: `AWD-${row.id.slice(4)}`,
    state,
    hold_kind: state === 'ON_HOLD' ? 'MANUAL' : '',
    pre_hold_state: state === 'ON_HOLD' ? 'ACTIVE' : null,
    activated_at: path.includes('ACTIVE') ? at : null,
    starts_on: start,
    ends_on: end,
    amount_minor: null,
    currency: null,
    conditions: start ? 'Keep passing grades and send a transcript each year.' : '',
    created_at: at,
    version: path.length,
    history: path.map((to, i) => ({
      sequence: i + 1,
      action: STEP[to],
      from_state: path[i - 1] ?? '',
      to_state: to,
      reason: BEFORE,
      actor_name: LEAD,
      created_at: at,
    })),
  }
}

function caseOf(row: Row): CaseRecord {
  const year = row.id.slice(4, 6)
  const at = `${row.received ?? `20${year}-02-03`}T08:00:00Z`
  const assignments = Array.from({ length: row.reviewers }, (_, i) => ({
    id: `${row.id}-R${i + 1}`,
    reviewer_id: `REVIEWER-${i + 1}`,
    reviewer_name: `Reviewer ${i + 1}`,
    state: 'ASSIGNED' as const,
    assigned_at: at,
    conflict_declared_at: null,
    conflict_reason: '',
    removed_at: null,
    removal_reason: '',
    version: i < row.reviews ? 2 : 1,
  }))
  const reviews = assignments.slice(0, row.reviews).map((assignment) => ({
    id: `${assignment.id}-V1`,
    assignment_id: assignment.id,
    reviewer_id: assignment.reviewer_id,
    reviewer_name: assignment.reviewer_name,
    revision_number: 1,
    recommendation: row.state === 'DECLINED' ? ('DECLINE' as const) : ('AWARD' as const),
    rationale: BEFORE,
    submitted_at: at,
  }))
  return {
    id: row.id,
    version: 1,
    archivedAt: null,
    cycle_id: `PSS-20${year}`,
    graduate_id: row.graduate,
    course_label: row.course,
    state: row.state,
    source: 'PORTAL',
    current_revision: 1,
    current_material_revision: 1,
    received_on: row.received,
    withdrawal_reason: row.state === 'WITHDRAWN' ? BEFORE : '',
    checklist: CHECKLIST.map((item_key, i) => ({
      item_key,
      is_required: true,
      status: i < row.items ? 'VERIFIED' : 'PENDING',
      evidence_ref: '',
      verified_by_name: i < row.items ? LEAD : '',
      verified_at: i < row.items ? at : null,
    })),
    revisions: [
      { revision_number: 1, kind: 'INITIAL', is_material: true, course_label: row.course, summary: 'Application started.', created_by_name: row.graduate, created_at: at },
    ],
    assignments,
    reviews,
    decisions:
      row.state === 'APPROVED' || row.state === 'DECLINED'
        ? [
            {
              id: `${row.id}-D1`,
              revision_number: 1,
              outcome: row.state,
              decided_by_id: null,
              decided_by_name: LEAD,
              decided_at: null,
              decided_on: row.received,
              date_precision: 'DATE',
              source: 'HISTORICAL_IMPORT',
              supporting_review_id: null,
              supersedes_id: null,
              reason: BEFORE,
            },
          ]
        : [],
    award: awardOf(row, at),
    conflicts: [],
    portal_version: 1,
    created_at: at,
    updated_at: at,
  }
}

export const caseSeeds = (): CaseRecord[] => rows.map(caseOf)
