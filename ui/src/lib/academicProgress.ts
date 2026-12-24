import { refreshAllStores } from './mockStore'
import { assertCanReadVia, canReadBeneficiaryVia } from './authContext'
import type { Page } from './beneficiaryList'
import { asOfDate } from './engagement'
import { graduateRows, isCurrent, type Enrolment } from './graduates'
import { applySort, type SortState, type SortValue } from './sort'
import { memberName } from './teamMembers'

export const observationStates = ['Unknown', 'On Track', 'Needs Follow-up', 'On Hold', 'Completed', 'Withdrawn'] as const
export type ObservationState = (typeof observationStates)[number]

export const observationStateStyles: Record<ObservationState, string> = {
  Unknown: 'bg-surface-muted text-ink-soft',
  'On Track': 'bg-success/10 text-success',
  'Needs Follow-up': 'bg-danger/10 text-danger',
  'On Hold': 'bg-warning/10 text-warning',
  Completed: 'bg-action/10 text-action',
  Withdrawn: 'bg-surface-muted text-ink-soft',
}

export interface Observation {
  id: string
  state: ObservationState
  effectiveDate: string
  period: string
  grade: { value: string; scale: string } | null
  evidence: string | null
  actor: string
  recordedAt: string
  correction: { supersedes: string; reason: string } | null
  followUp: { reason: string; owner: string } | null
}

export interface ProgressRow {
  key: string
  graduateId: string
  name: string
  initials: string
  enrolment: Enrolment
  current: Observation | null
  history: Observation[]
}

export interface ProgressQuery {
  search: string
  state: ObservationState | 'all'
  page: number
  pageSize: number
  /** the whole list is ordered before it is paged */
  sort?: SortState | null
}

export interface CorrectionItem {
  row: ProgressRow
  correction: Observation
  replaced: Observation
}

export interface ProgressSummary {
  inStudy: number
  followUps: number
  unknown: number
  corrections: CorrectionItem[]
}


interface ObservationSeed {
  id: string
  graduateId: string
  course: string
  state: ObservationState
  effectiveDate: string
  period: string
  grade?: { value: string; scale: string }
  evidence?: string
  actorId: string
  recordedAt: string
  correction?: { supersedes: string; reason: string }
  followUp?: { reason: string; ownerId: string }
}

const seeds: readonly ObservationSeed[] = [
  { id: 'OBS-001', graduateId: 'KH-0412', course: 'BSc Nursing', state: 'On Track', effectiveDate: '2024-09-20', period: 'Year 1, Semester 1', grade: { value: 'B', scale: 'A to E' }, evidence: 'Results slip', actorId: 'VOL-002', recordedAt: '2024-09-23' },
  { id: 'OBS-002', graduateId: 'KH-0412', course: 'BSc Nursing', state: 'On Track', effectiveDate: '2025-03-14', period: 'Year 1, Semester 2', grade: { value: 'B+', scale: 'A to E' }, evidence: 'Results slip', actorId: 'VOL-002', recordedAt: '2025-03-14' },
  { id: 'OBS-003', graduateId: 'KH-0388', course: 'BCom', state: 'Needs Follow-up', effectiveDate: '2024-11-20', period: 'Year 2, Semester 1', actorId: 'VOL-003', recordedAt: '2024-11-20', followUp: { reason: 'Semester results not received', ownerId: 'VOL-003' } },
  { id: 'OBS-004', graduateId: 'KH-0421', course: 'Diploma in Clinical Medicine', state: 'On Track', effectiveDate: '2025-04-02', period: 'Module 1', grade: { value: 'Credit', scale: 'Distinction, Credit, Pass' }, evidence: 'Transcript', actorId: 'VOL-002', recordedAt: '2025-04-03' },
  { id: 'OBS-005', graduateId: 'KH-0421', course: 'Diploma in Clinical Medicine', state: 'On Track', effectiveDate: '2025-04-02', period: 'Module 1', grade: { value: 'Pass', scale: 'Distinction, Credit, Pass' }, evidence: 'Transcript', actorId: 'VOL-002', recordedAt: '2025-04-05', correction: { supersedes: 'OBS-004', reason: 'Grade was copied from the wrong line of the transcript' } },
  { id: 'OBS-006', graduateId: 'KH-0405', course: 'BSc Computer Science', state: 'On Track', effectiveDate: '2025-02-18', period: 'Year 2, Semester 1', grade: { value: '62', scale: '0 to 100' }, evidence: 'Student portal screenshot', actorId: 'VOL-009', recordedAt: '2025-02-18' },
  { id: 'OBS-007', graduateId: 'KH-0379', course: 'Diploma in Electrical Engineering', state: 'On Track', effectiveDate: '2024-03-10', period: 'Stage 2', actorId: 'VOL-002', recordedAt: '2024-03-12' },
  { id: 'OBS-008', graduateId: 'KH-0379', course: 'Diploma in Electrical Engineering', state: 'On Hold', effectiveDate: '2024-09-05', period: 'Stage 3', evidence: 'Call note', actorId: 'VOL-002', recordedAt: '2024-09-05' },
  { id: 'OBS-009', graduateId: 'KH-0391', course: 'LLB', state: 'On Track', effectiveDate: '2025-01-30', period: 'Year 1, Semester 1', grade: { value: 'B', scale: 'A to E' }, evidence: 'Results slip', actorId: 'VOL-009', recordedAt: '2025-01-30' },
  { id: 'OBS-010', graduateId: 'KH-0350', course: 'BSc Nursing', state: 'On Track', effectiveDate: '2024-08-15', period: 'Year 3, Semester 2', actorId: 'VOL-002', recordedAt: '2024-08-16' },
  { id: 'OBS-011', graduateId: 'KH-0350', course: 'BSc Nursing', state: 'On Hold', effectiveDate: '2025-03-01', period: 'Year 4, Semester 1', evidence: 'Email from the graduate', actorId: 'VOL-002', recordedAt: '2025-03-01' },
  { id: 'OBS-012', graduateId: 'KH-0362', course: 'BEd Science', state: 'On Track', effectiveDate: '2024-06-10', period: 'Year 3, Semester 2', grade: { value: 'B', scale: 'A to E' }, evidence: 'Results slip', actorId: 'VOL-003', recordedAt: '2024-06-10' },
  { id: 'OBS-013', graduateId: 'KH-0344', course: 'Diploma in Nursing', state: 'Completed', effectiveDate: '2024-12-13', period: 'Final', grade: { value: 'Credit', scale: 'Distinction, Credit, Pass' }, evidence: 'Diploma certificate', actorId: 'VOL-009', recordedAt: '2024-12-13' },
  { id: 'OBS-014', graduateId: 'KH-0371', course: 'BSc Actuarial Science', state: 'On Track', effectiveDate: '2025-04-10', period: 'Year 2, Semester 1', grade: { value: '68', scale: '0 to 100' }, evidence: 'Student portal screenshot', actorId: 'VOL-001', recordedAt: '2025-04-10' },
]

for (const seed of seeds) {
  if (seed.effectiveDate > asOfDate) throw new Error(`${seed.id} is dated in the future`)
}

const supersededIds: ReadonlySet<string> = new Set(
  seeds.flatMap((s) => (s.correction ? [s.correction.supersedes] : [])),
)

function buildObservations(): (Observation & { enrolmentKey: string })[] {
  return seeds.map(({ graduateId, course, actorId, followUp, grade, evidence, correction, ...seed }) => ({
    ...seed,
    enrolmentKey: `${graduateId}:${course}`,
    grade: grade ?? null,
    evidence: evidence ?? null,
    actor: memberName(actorId),
    correction: correction ?? null,
    followUp: followUp ? { reason: followUp.reason, owner: memberName(followUp.ownerId) } : null,
  }))
}

function currentOf(history: readonly Observation[], key: string): Observation | null {
  const live = history.filter((o) => !supersededIds.has(o.id))
  const dates = live.map((o) => `${o.effectiveDate}|${o.period}`)
  if (new Set(dates).size !== dates.length) throw new Error(`${key} has two live facts for one date and period`)
  return live[0] ?? null
}

const progressRows = (): ProgressRow[] => {
  const observations = buildObservations()
  return graduateRows(['Education'])
    .filter((g) => g.status !== 'Archived')
    .flatMap((g) =>
      g.enrolments.map((enrolment) => {
        const key = `${g.id}:${enrolment.course}`
        const history = observations
          .filter((o) => o.enrolmentKey === key)
          .sort((a, b) => b.effectiveDate.localeCompare(a.effectiveDate) || b.recordedAt.localeCompare(a.recordedAt))
        const current = currentOf(history, key)
        return { key, graduateId: g.id, name: g.name, initials: g.initials, enrolment, current, history }
      }),
    )
}

/** Zero when the actor cannot read this graduate's education records, so badges and impact lists never leak a count. */
export const observationCount = (graduateId: string) =>
  canReadBeneficiaryVia(['Education'], graduateId) ? seeds.filter((o) => o.graduateId === graduateId).length : 0

export const isSuperseded = (o: Observation) => supersededIds.has(o.id)

export const currentState = (row: ProgressRow): ObservationState => row.current?.state ?? 'Unknown'

export async function fetchProgressSummary(): Promise<ProgressSummary> {
  assertCanReadVia(['Education'])
  await refreshAllStores()
  const rows = progressRows()
  const inStudy = rows.filter((r) => isCurrent(r.enrolment))
  return {
    inStudy: inStudy.length,
    followUps: rows.filter((r) => currentState(r) === 'Needs Follow-up').length,
    unknown: inStudy.filter((r) => currentState(r) === 'Unknown').length,
    corrections: rows.flatMap((row) =>
      row.history.flatMap((correction) => {
        const replaced = correction.correction && row.history.find((o) => o.id === correction.correction?.supersedes)
        return replaced ? [{ row, correction, replaced }] : []
      }),
    ),
  }
}

/** The columns the list can be sorted by, keyed as the table's sortKey */
const progressSortValues: Record<string, ((r: ProgressRow) => SortValue) | undefined> = {
  name: (r) => r.name,
  course: (r) => r.enrolment.course,
  observation: (r) => currentState(r),
  followUp: (r) => r.current?.followUp?.reason,
  history: (r) => r.history.length,
}

export async function fetchProgress(query: ProgressQuery): Promise<Page<ProgressRow>> {
  assertCanReadVia(['Education'])
  await refreshAllStores()
  const term = query.search.trim().toLowerCase()
  const matches = progressRows().filter(
    (r) =>
      (query.state === 'all' || currentState(r) === query.state) &&
      (!term ||
        r.name.toLowerCase().includes(term) ||
        r.graduateId.toLowerCase().includes(term) ||
        r.enrolment.course.toLowerCase().includes(term)),
  )
  const ordered = applySort(matches, query.sort, progressSortValues)
  const pageSize = Math.max(1, Math.floor(query.pageSize) || 1)
  const page = Math.max(1, Math.floor(query.page) || 1)
  const start = (page - 1) * pageSize
  return { rows: ordered.slice(start, start + pageSize), total: matches.length }
}
