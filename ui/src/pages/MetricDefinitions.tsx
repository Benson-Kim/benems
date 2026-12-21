import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Info, SearchX } from 'lucide-react'
import { EmptyState } from '@/components/ui/EmptyState'
import { FilterSelect } from '@/components/ui/FilterSelect'
import { SearchInput } from '@/components/ui/SearchInput'
import { formatDate } from '@/lib/dates'
import {
  defaultMetricDefinitionFilters,
  definitionLabel,
  fetchMetricDefinitions,
  metricAreas,
  reportingRules,
  type MetricDefinition,
  type MetricDefinitionFilters,
} from '@/lib/metricDefinitions'

function DefinitionCard({ metric }: { metric: MetricDefinition }) {
  return (
    <article className="rounded-xl border border-line bg-surface p-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <h2 className="text-sm font-semibold text-ink">{metric.name}</h2>
        <span className="rounded-full border border-line bg-surface-muted px-2.5 py-0.5 text-xs font-medium text-ink-soft">{metric.area}</span>
      </div>
      <p className="mt-2.5 text-xs leading-relaxed text-ink">{metric.definition}</p>
      {metric.rules.length > 0 && (
        <ul className="mt-2.5 list-disc space-y-1 pl-5 text-xs text-ink-soft">
          {metric.rules.map((rule) => (
            <li key={rule}>{rule}</li>
          ))}
        </ul>
      )}
      <dl className="mt-4 flex flex-wrap gap-x-6 gap-y-1 border-t border-line pt-3 text-xs text-ink-soft">
        <div className="flex gap-1.5">
          <dt>Definition version</dt>
          <dd className="font-medium text-ink">{definitionLabel(metric)}</dd>
        </div>
        <div className="flex gap-1.5">
          <dt>Effective from</dt>
          <dd className="font-medium tabular-nums text-ink">{formatDate(metric.effectiveFrom)}</dd>
        </div>
      </dl>
    </article>
  )
}

export function MetricDefinitions() {
  const [filters, setFilters] = useState<MetricDefinitionFilters>(defaultMetricDefinitionFilters)
  const { data, isPending, isError } = useQuery({
    queryKey: ['metric-definitions', filters],
    queryFn: () => fetchMetricDefinitions(filters),
  })

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-ink">Metric definitions</h1>
        <p className="text-sm text-ink-soft">The exact definition behind every count and ratio the reports show.</p>
      </div>

      <div className="flex items-start gap-2.5 rounded-xl bg-action/5 p-4 text-xs leading-relaxed text-ink-soft">
        <Info className="mt-0.5 size-4 shrink-0 text-action" aria-hidden="true" />
        <ul className="space-y-1">
          {reportingRules.map((rule) => (
            <li key={rule}>{rule}</li>
          ))}
        </ul>
      </div>

      <div className="flex flex-col gap-3 sm:flex-row">
        <SearchInput
          label="Search metric definitions"
          value={filters.search}
          placeholder="Search by metric or wording"
          onChange={(search) => setFilters((f) => ({ ...f, search }))}
        />
        <FilterSelect
          label="Area"
          allLabel="All areas"
          value={filters.area}
          options={metricAreas}
          onChange={(area) => setFilters((f) => ({ ...f, area }))}
          className="sm:w-56"
        />
      </div>

      {isError && <p className="text-sm text-danger">The metric definitions could not be loaded. Try again shortly.</p>}
      {isPending && <p className="text-sm text-ink-soft">Loading the definitions…</p>}

      {data && data.total === 0 && (
        <EmptyState icon={SearchX} title="No metric matches">
          Try another search or area.
        </EmptyState>
      )}

      {data && data.total > 0 && (
        <div className="animate-content-in space-y-6">
          <p className="text-sm text-ink-soft">
            {data.total} {data.total === 1 ? 'definition' : 'definitions'}
          </p>
          <div className="grid gap-4 xl:grid-cols-2">
            {data.rows.map((m) => (
              <DefinitionCard key={m.id} metric={m} />
            ))}
          </div>
        </div>
      )}
    </div>
  )
}
