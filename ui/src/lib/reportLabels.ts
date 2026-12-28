import { refreshAllStores } from './mockStore'
import { orgTodayIso } from './dates'
import { defaultMetricDefinitionFilters, definitionLabel, fetchMetricDefinitions } from './metricDefinitions'
import { canAccessSection } from './permissions'
import { isServerApiMode } from './apiMode'
import { publicFiguresApi } from './publicFiguresApi'
import { fetchPublicProjection } from './publicProjection'
import { signedInUser } from './session'
import type { Page } from './beneficiaryList'

interface Stamp {
  asOf: string
  generatedAt: string
  printedVersion?: string
}

interface ReportSource {
  id: string
  report: string
  href: string
  scope: string
  metrics: readonly string[]
  /** Null while there is nothing to label, such as figures nobody has published yet. */
  stamp: () => Promise<Stamp | null>
}

export interface ReportLabel {
  id: string
  report: string
  href: string
  scope: string
  asOf: string
  generatedAt: string
  definitions: readonly string[]
  problems: readonly string[]
}

/** These pages count when they are opened, so they are as recent as the moment they are read. */
const countedNow = async (): Promise<Stamp> => {
  const now = new Date()
  return { asOf: orgTodayIso(now), generatedAt: now.toISOString() }
}

const newestPublished = async (): Promise<Stamp | null> => {
  const { sets } = await publicFiguresApi.published()
  const newest = sets.map((s) => s.asOf).sort().at(-1)
  return newest ? { asOf: newest.slice(0, 10), generatedAt: newest } : null
}

const sources: readonly ReportSource[] = [
  {
    id: 'graduates',
    report: 'Graduate list',
    href: '/graduates',
    scope: 'Graduates with a KH code, staff view',
    metrics: ['Graduate count'],
    stamp: countedNow,
  },
  {
    id: 'academic-progress',
    report: 'Academic progress',
    href: '/academic-progress',
    scope: 'Graduates with a course enrolment, current observations',
    metrics: ['Academic coverage', 'Follow-up'],
    stamp: countedNow,
  },
  {
    id: 'scholarships',
    report: 'Scholarships',
    href: '/scholarships',
    scope: 'Cases and awards in the open cycles',
    metrics: ['Scholarship workload', 'Active holders'],
    stamp: countedNow,
  },
  {
    id: 'events',
    report: 'Events',
    href: '/events',
    scope: 'Graduate events in the reporting window',
    metrics: ['Graduate event engagement'],
    stamp: countedNow,
  },
  {
    id: 'missions',
    report: 'Mission trips',
    href: '/missions',
    scope: 'Current and completed mission trips',
    metrics: [
      'Mission adult participation',
      'School visits delivered',
      'Retreat student attendance',
      'Three-day graduate leader completion',
      'Mission readiness',
    ],
    stamp: countedNow,
  },
  {
    id: 'public-projection',
    report: 'Public projection',
    href: '/public-projection',
    scope: 'Public counts by group, cells below 5 suppressed',
    metrics: ['Graduate count'],
    stamp: async () => {
      if (isServerApiMode) return newestPublished()
      const { asOf, generatedAt, definitionVersion } = await fetchPublicProjection()
      return { asOf, generatedAt, printedVersion: definitionVersion }
    },
  },
]

export async function fetchReportLabels(): Promise<Page<ReportLabel>> {
  if (!canAccessSection(signedInUser, 'Reports')) return { rows: [], total: 0 }
  await refreshAllStores()
  const { rows: metrics } = await fetchMetricDefinitions(defaultMetricDefinitionFilters)
  const current = new Map(metrics.map((m) => [m.name, definitionLabel(m)]))

  const labels = await Promise.all(
    sources.map(async ({ id, report, href, scope, metrics: names, stamp }): Promise<ReportLabel | null> => {
      const stamped = await stamp()
      if (!stamped) return null
      const { asOf, generatedAt, printedVersion } = stamped
      const definitions = names.flatMap((name) => current.get(name) ?? [])
      const problems = [
        ...names.filter((name) => !current.has(name)).map((name) => `No metric definition is named "${name}".`),
        ...(printedVersion && !definitions.includes(printedVersion)
          ? [`The report prints "${printedVersion}", which is not a current definition.`]
          : []),
        ...(orgTodayIso(new Date(generatedAt)) < asOf ? ['It was generated before its as-of date.'] : []),
      ]
      return { id, report, href, scope, asOf, generatedAt, definitions, problems }
    }),
  )
  const rows = labels.filter((label) => label !== null)
  return { rows, total: rows.length }
}
