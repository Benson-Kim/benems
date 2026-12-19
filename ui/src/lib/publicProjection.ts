import { asOfDate } from './engagement'
import { currentEnrolments, graduateRows, type GraduateRow } from './graduates'
import { defaultMetricDefinitionFilters, definitionLabel, fetchMetricDefinitions } from './metricDefinitions'

export const suppressionThreshold = 5

const projectedMetric = 'Graduate count'

export type Suppression = 'Below threshold' | 'Protects another cell'

export interface ProjectionCell {
  label: string
  value: number | null
  suppressed: Suppression | null
}

export interface ProjectionTable {
  title: string
  definition: string
  cells: ProjectionCell[]
  total: number | null
}

export interface PublicProjection {
  scope: string
  asOf: string
  generatedAt: string
  definitionVersion: string
  approval: { state: 'Awaiting approval'; gate: string; owner: string }
  tables: ProjectionTable[]
}

function project(title: string, definition: string, rows: readonly GraduateRow[], groupOf: (g: GraduateRow) => string): ProjectionTable {
  const counts = new Map<string, number>()
  for (const g of rows) counts.set(groupOf(g), (counts.get(groupOf(g)) ?? 0) + 1)
  const groups = [...counts].map(([label, count]) => ({
    label,
    count,
    suppressed: count < suppressionThreshold ? ('Below threshold' as Suppression) : null,
  }))
  const total = rows.length >= suppressionThreshold ? rows.length : null
  if (total !== null && groups.filter((c) => c.suppressed).length === 1) {
    const next = groups.filter((c) => !c.suppressed).sort((a, b) => a.count - b.count)[0]
    if (next) next.suppressed = 'Protects another cell'
  }
  return {
    title,
    definition,
    total,
    cells: groups
      .sort((a, b) => a.label.localeCompare(b.label))
      .map(({ label, count, suppressed }) => ({ label, value: suppressed ? null : count, suppressed })),
  }
}

function studyStatus(g: GraduateRow) {
  if (currentEnrolments(g).length > 0) return 'In study'
  if (g.enrolments.some((e) => e.state === 'Completed')) return 'Completed a course'
  return 'Not enrolled'
}

export async function fetchPublicProjection(): Promise<PublicProjection> {
  const { rows: metrics } = await fetchMetricDefinitions(defaultMetricDefinitionFilters)
  const metric = metrics.find((m) => m.name === projectedMetric)
  if (!metric) throw new Error(`No metric definition is named "${projectedMetric}".`)
  const graduates = graduateRows().filter((g) => g.status !== 'Archived')
  return {
    scope: 'Graduates with a KH code, archived records excluded',
    asOf: asOfDate,
    generatedAt: `${asOfDate}T06:00:00Z`,
    definitionVersion: definitionLabel(metric),
    approval: { state: 'Awaiting approval', gate: 'G08', owner: 'Data owner' },
    tables: [
      project('Graduates by KCSE year', 'Each graduate counted once, by the year they sat KCSE.', graduates, (g) => (g.kcseYear === null ? 'Unknown' : String(g.kcseYear))),
      project('Graduates by study status', 'Each graduate counted once. In study means an active or on-hold course.', graduates, studyStatus),
    ],
  }
}
