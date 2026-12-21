import { refreshAllStores } from './mockStore'
import type { Page } from './beneficiaryList'

export const metricAreas = ['Graduates', 'Academic progress', 'Scholarships', 'Events', 'Mission trips', 'Across areas'] as const
export type MetricArea = (typeof metricAreas)[number]

export interface MetricDefinition {
  id: string
  name: string
  area: MetricArea
  version: number
  effectiveFrom: string
  definition: string
  rules: string[]
}

export interface MetricDefinitionFilters {
  search: string
  area: MetricArea | 'all'
}

export const defaultMetricDefinitionFilters: MetricDefinitionFilters = { search: '', area: 'all' }

export const reportingRules = [
  'Every report states its scope, as-of date, generated time and definition version.',
  'A ratio with a zero denominator is blank, never 0%.',
  'Unknown and missing values stay blank, never 0.',
  'Overlapping course or cycle groups are never added together to claim a distinct-person total.',
] as const

const effectiveFrom = '2026-11-08'

const definitions: MetricDefinition[] = [
  {
    id: 'graduate-count',
    name: 'Graduate count',
    area: 'Graduates',
    version: 1,
    effectiveFrom,
    definition: 'Distinct non-archived graduate IDs in authorized scope at report time.',
    rules: [],
  },
  {
    id: 'academic-coverage',
    name: 'Academic coverage',
    area: 'Academic progress',
    version: 1,
    effectiveFrom,
    definition:
      'Graduates with active or on-hold enrollment and an update within the selected window, divided by graduates with such enrollment.',
    rules: ['Shows the numerator, denominator, window and unknowns beside the ratio.', 'Blank when no graduate has such enrollment.'],
  },
  {
    id: 'scholarship-workload',
    name: 'Scholarship workload',
    area: 'Scholarships',
    version: 1,
    effectiveFrom,
    definition: 'Current application count by cycle and state, one per graduate per cycle.',
    rules: [],
  },
  {
    id: 'active-holders',
    name: 'Active holders',
    area: 'Scholarships',
    version: 1,
    effectiveFrom,
    definition: 'Distinct graduates with an ACTIVE award whose known dates include the report date.',
    rules: ['Awards with incomplete dates are shown separately.'],
  },
  {
    id: 'graduate-event-engagement',
    name: 'Graduate event engagement',
    area: 'Events',
    version: 1,
    effectiveFrom,
    definition: 'Distinct linked Graduate IDs with qualifying actual attendance.',
    rules: ['US visitors without a Graduate link are excluded.', 'RSVPs are reported separately from attendance.'],
  },
  {
    id: 'follow-up',
    name: 'Follow-up',
    area: 'Across areas',
    version: 1,
    effectiveFrom,
    definition: 'Explicit academic flags, outstanding required case items and due tasks, each with a reason and an owner.',
    rules: [],
  },
  {
    id: 'mission-adult-participation',
    name: 'Mission adult participation',
    area: 'Mission trips',
    version: 1,
    effectiveFrom,
    definition: 'Distinct TeamMember IDs by primary group.',
    rules: [
      'A graduate counts in graduate metrics only through a verified link, never as a second person.',
      'Root-trip and child attendance are never summed to create distinct people.',
    ],
  },
  {
    id: 'school-visits-delivered',
    name: 'School visits delivered',
    area: 'Mission trips',
    version: 1,
    effectiveFrom,
    definition: 'Distinct completed SCHOOL_VISIT events and distinct partner-school IDs.',
    rules: ['Cancelled visits are excluded.', 'One school visited twice is one school.'],
  },
  {
    id: 'retreat-student-attendance',
    name: 'Retreat student attendance',
    area: 'Mission trips',
    version: 1,
    effectiveFrom,
    definition: 'Sum of actual school/day counts, reported as student-days, not unique students.',
    rules: [
      'Per-day totals are shown separately.',
      'A missing daily count stays unknown, not zero.',
      'No unique-student total is computed or published from these counts.',
    ],
  },
  {
    id: 'three-day-leader-completion',
    name: 'Three-day graduate leader completion',
    area: 'Mission trips',
    version: 1,
    effectiveFrom,
    definition: 'Distinct linked graduates recorded ATTENDED on all three completed retreat days.',
    rules: [
      'Any-day attendance is a separate metric.',
      'Uses the authoritative per-day adult attendance, rolled up the same way every time to event attendance.',
    ],
  },
  {
    id: 'mission-readiness',
    name: 'Mission readiness',
    area: 'Mission trips',
    version: 2,
    effectiveFrom: '2026-11-18',
    definition: 'Current valid approval and check status at the current programme revision, or Cancelled for a cancelled trip.',
    rules: ['Never inferred from a completed task or an old approval.', 'A cancelled trip reads Cancelled, whatever its approvals say.'],
  },
]

export function definitionLabel(d: Pick<MetricDefinition, 'name' | 'version'>) {
  return `${d.name} v${d.version}`
}
function matches(d: MetricDefinition, { search, area }: MetricDefinitionFilters) {
  if (area !== 'all' && d.area !== area) return false
  const q = search.trim().toLowerCase()
  return !q || [d.name, d.definition, ...d.rules].some((text) => text.toLowerCase().includes(q))
}

export async function fetchMetricDefinitions(filters: MetricDefinitionFilters): Promise<Page<MetricDefinition>> {
  await refreshAllStores()
  const rows = definitions.filter((d) => matches(d, filters))
  return { rows, total: rows.length }
}
