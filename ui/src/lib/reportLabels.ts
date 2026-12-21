import { refreshAllStores } from './mockStore'
import { asOfDate } from './engagement'
import { defaultMetricDefinitionFilters, definitionLabel, fetchMetricDefinitions } from './metricDefinitions'
import { canAccessSection } from './permissions'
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
  stamp: () => Promise<Stamp>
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

const dailyRun = async (): Promise<Stamp> => ({ asOf: asOfDate, generatedAt: `${asOfDate}T06:00:00Z` })

const sources: readonly ReportSource[] = [
  {
    id: 'graduates',
    report: 'Graduate list',
    href: '/graduates',
    scope: 'Graduates with a KH code, staff view',
    metrics: ['Graduate count'],
    stamp: dailyRun,
  },
  {
    id: 'academic-progress',
    report: 'Academic progress',
    href: '/academic-progress',
    scope: 'Graduates with a course enrolment, current observations',
    metrics: ['Academic coverage', 'Follow-up'],
    stamp: dailyRun,
  },
  {
    id: 'scholarships',
    report: 'Scholarships',
    href: '/scholarships',
    scope: 'Cases and awards in the open cycles',
    metrics: ['Scholarship workload', 'Active holders'],
    stamp: dailyRun,
  },
  {
    id: 'events',
    report: 'Events',
    href: '/events',
    scope: 'Graduate events in the reporting window',
    metrics: ['Graduate event engagement'],
    stamp: dailyRun,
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
    stamp: dailyRun,
  },
  {
    id: 'public-projection',
    report: 'Public projection',
    href: '/public-projection',
    scope: 'Public counts by group, cells below 5 left blank',
    metrics: ['Graduate count'],
    stamp: async () => {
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

  const rows = await Promise.all(
    sources.map(async ({ id, report, href, scope, metrics: names, stamp }): Promise<ReportLabel> => {
      const { asOf, generatedAt, printedVersion } = await stamp()
      const definitions = names.flatMap((name) => current.get(name) ?? [])
      const problems = [
        ...names.filter((name) => !current.has(name)).map((name) => `No metric definition is named "${name}".`),
        ...(printedVersion && !definitions.includes(printedVersion)
          ? [`The report prints "${printedVersion}", which is not a current definition.`]
          : []),
        ...(generatedAt.slice(0, 10) < asOf ? ['It was generated before its as-of date.'] : []),
      ]
      return { id, report, href, scope, asOf, generatedAt, definitions, problems }
    }),
  )
  return { rows, total: rows.length }
}
