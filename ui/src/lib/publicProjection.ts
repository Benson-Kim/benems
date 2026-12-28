import { refreshAllStores } from './mockStore'
import { orgTodayIso } from './dates'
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

interface CountedGroup {
  label: string
  count: number
  suppressed: Suppression | null
}

interface CountedTable {
  title: string
  definition: string
  groups: CountedGroup[]
  total: number | null
}

/** One way of grouping a cohort into a table. */
export interface ProjectionDimension {
  title: string
  definition: string
  groupOf: (g: GraduateRow) => string
}

/**
 * Hides the smallest shown cells until at least two are hidden and together they reach the
 * threshold, so the hidden cells cannot be worked out from what is shown plus the total.
 */
function protectHiddenCells(groups: CountedGroup[]) {
  const hidden = () => groups.filter((c) => c.suppressed)
  while (hidden().length < 2 || hidden().reduce((sum, c) => sum + c.count, 0) < suppressionThreshold) {
    const next = groups.filter((c) => !c.suppressed).sort((a, b) => a.count - b.count)[0]
    if (!next) break
    next.suppressed = 'Suppressed'
  }
}

function count({ title, definition, groupOf }: ProjectionDimension, rows: readonly GraduateRow[]): CountedTable {
  const counts = new Map<string, number>()
  for (const g of rows) counts.set(groupOf(g), (counts.get(groupOf(g)) ?? 0) + 1)
  const groups = [...counts].map(([label, count]): CountedGroup => ({
    label,
    count,
    suppressed: count < suppressionThreshold ? 'Suppressed' : null,
  }))
  let total: number | null = rows.length >= suppressionThreshold ? rows.length : null
  if (total !== null && groups.some((c) => c.suppressed)) {
    protectHiddenCells(groups)
    // With a small total, the hidden cells can be pinned down exactly (A=1 and B=5 of a total of 6
    // leave only one split that clears the threshold), so the total goes too.
    if (groups.every((c) => c.suppressed) || total < 2 * suppressionThreshold) total = null
  }
  return { title, definition, groups, total }
}

/**
 * Tables over the same cohort share one total. A total shown in one table would undo its
 * suppression in another, and so would a table showing every cell, since its cells add up to the
 * total. Once any table hides the total, every table hides it and hides enough cells that none adds up.
 */
function suppressSharedTotal(tables: readonly CountedTable[]) {
  if (!tables.some((t) => t.total === null)) return
  for (const t of tables) {
    t.total = null
    protectHiddenCells(t.groups)
  }
}

const publish = ({ title, definition, groups, total }: CountedTable): ProjectionTable => ({
  title,
  definition,
  total,
  cells: [...groups]
    .sort((a, b) => a.label.localeCompare(b.label))
    .map(({ label, count, suppressed }) => ({ label, value: suppressed ? null : count, suppressed })),
})

/** Counts rows per group and suppresses small cells in a single table. */
export function project(title: string, definition: string, rows: readonly GraduateRow[], groupOf: (g: GraduateRow) => string): ProjectionTable {
  return publish(count({ title, definition, groupOf }, rows))
}

/** Projects one cohort several ways, suppressing across the tables so none reveals what another hides. */
export function projectCohort(rows: readonly GraduateRow[], dimensions: readonly ProjectionDimension[]): ProjectionTable[] {
  const tables = dimensions.map((d) => count(d, rows))
  suppressSharedTotal(tables)
  return tables.map(publish)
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
  const now = new Date()
  return {
    scope: 'Graduates with a KH code, archived records excluded',
    asOf: orgTodayIso(now),
    generatedAt: now.toISOString(),
    definitionVersion: definitionLabel(metric),
    approval: { state: 'Awaiting approval', gate: 'G08', owner: 'Data owner' },
    tables: projectCohort(graduates, [
      { title: 'Graduates by KCSE year', definition: 'Each graduate counted once, by the year they sat KCSE.', groupOf: (g) => (g.kcseYear === null ? 'Unknown' : String(g.kcseYear)) },
      { title: 'Graduates by study status', definition: 'Each graduate counted once. In study means an active or on-hold course.', groupOf: studyStatus },
    ]),
  }
}
