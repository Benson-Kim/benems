import { refreshAllStores } from './mockStore'
import { asOfDate } from './engagement'
import { UserFacingError } from './errors'
import { currentEnrolments, graduateRows, type GraduateRow } from './graduates'
import { defaultMetricDefinitionFilters, definitionLabel, fetchMetricDefinitions } from './metricDefinitions'
import { canAccessSection } from './permissions'
import { signedInUser } from './session'

export const suppressionThreshold = 5

const projectedMetric = 'Graduate count'

/**
 * Every hidden cell carries the same label: telling primary (below threshold) and complementary
 * suppression apart would hint which hidden cell is the small one.
 */
export type Suppression = 'Suppressed'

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

/** Counts rows per group and suppresses small cells; exported for tests. */
export function project(title: string, definition: string, rows: readonly GraduateRow[], groupOf: (g: GraduateRow) => string): ProjectionTable {
  const counts = new Map<string, number>()
  for (const g of rows) counts.set(groupOf(g), (counts.get(groupOf(g)) ?? 0) + 1)
  const groups = [...counts].map(([label, count]) => ({
    label,
    count,
    suppressed: count < suppressionThreshold ? ('Suppressed' as Suppression) : null,
  }))
  let total: number | null = rows.length >= suppressionThreshold ? rows.length : null
  if (total !== null) {
    let suppressed = groups.filter((c) => c.suppressed)
    let suppressedSum = suppressed.reduce((sum, c) => sum + c.count, 0)
    while (suppressed.length > 0 && (suppressed.length === 1 || suppressedSum < suppressionThreshold)) {
      const next = groups.filter((c) => !c.suppressed).sort((a, b) => a.count - b.count)[0]
      if (!next) break
      next.suppressed = 'Suppressed'
      suppressed = groups.filter((c) => c.suppressed)
      suppressedSum += next.count
    }
    // With a small total, the hidden cells can be pinned down exactly (A=1 and B=5 of a total of 6
    // leave only one split that clears the threshold), so the total goes too.
    if (suppressed.length > 0 && (suppressed.length === groups.length || total < 2 * suppressionThreshold)) total = null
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

/**
 * Tables over the same cohort share one total, so a total shown in any of them would undo its
 * suppression in another: once one table hides it, every table hides it.
 */
export function suppressSharedTotal(tables: readonly ProjectionTable[]): ProjectionTable[] {
  const anyHidden = tables.some((t) => t.total === null)
  return tables.map((t) => (anyHidden ? { ...t, total: null } : t))
}

function studyStatus(g: GraduateRow) {
  if (currentEnrolments(g).length > 0) return 'In study'
  if (g.enrolments.some((e) => e.state === 'Completed')) return 'Completed a course'
  return 'Not enrolled'
}

export async function fetchPublicProjection(): Promise<PublicProjection> {
  if (!canAccessSection(signedInUser, 'Reports')) {
    throw new UserFacingError('You do not have permission to view public projections.')
  }
  await refreshAllStores()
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
    tables: suppressSharedTotal([
      project('Graduates by KCSE year', 'Each graduate counted once, by the year they sat KCSE.', graduates, (g) => (g.kcseYear === null ? 'Unknown' : String(g.kcseYear))),
      project('Graduates by study status', 'Each graduate counted once. In study means an active or on-hold course.', graduates, studyStatus),
    ]),
  }
}
