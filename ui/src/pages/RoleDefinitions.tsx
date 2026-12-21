import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Info, SearchX } from 'lucide-react'
import { EmptyState } from '@/components/ui/EmptyState'
import { FilterSelect } from '@/components/ui/FilterSelect'
import { SearchInput } from '@/components/ui/SearchInput'
import {
  accessRules,
  defaultRoleDefinitionFilters,
  fetchRoleDefinitions,
  roleAreas,
  type RoleDefinition,
  type RoleDefinitionFilters,
} from '@/lib/roleDefinitions'

function RoleCard({ role }: { role: RoleDefinition }) {
  return (
    <article className="rounded-xl border border-line bg-surface p-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <h2 className="text-sm font-semibold text-ink">{role.name}</h2>
        <span className="rounded-full border border-line bg-surface-muted px-2.5 py-0.5 text-xs font-medium text-ink-soft">{role.area}</span>
      </div>
      <dl className="mt-3 space-y-2.5 text-xs">
        <div>
          <dt className="text-xs font-medium text-ink-soft">Permitted work</dt>
          <dd className="mt-0.5 text-ink">{role.permittedWork}</dd>
        </div>
        <div>
          <dt className="text-xs font-medium text-ink-soft">Scope and limits</dt>
          <dd className="mt-0.5 text-ink">{role.scope}</dd>
        </div>
      </dl>
    </article>
  )
}

export function RoleDefinitions() {
  const [filters, setFilters] = useState<RoleDefinitionFilters>(defaultRoleDefinitionFilters)
  const { data, isPending, isError } = useQuery({
    queryKey: ['role-definitions', filters],
    queryFn: () => fetchRoleDefinitions(filters),
  })

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-ink">Role definitions</h1>
        <p className="text-sm text-ink-soft">
          What each role may do and where it stops. A role here is a definition, not a grant to any person.
        </p>
      </div>

      <div className="flex items-start gap-2.5 rounded-xl bg-action/5 p-4 text-xs leading-relaxed text-ink-soft">
        <Info className="mt-0.5 size-4 shrink-0 text-action" aria-hidden="true" />
        <ul className="space-y-1">
          {accessRules.map((rule) => (
            <li key={rule}>{rule}</li>
          ))}
        </ul>
      </div>

      <div className="flex flex-col gap-3 sm:flex-row">
        <SearchInput
          label="Search role definitions"
          value={filters.search}
          placeholder="Search by role or wording"
          onChange={(search) => setFilters((f) => ({ ...f, search }))}
        />
        <FilterSelect
          label="Area"
          allLabel="All areas"
          value={filters.area}
          options={roleAreas}
          onChange={(area) => setFilters((f) => ({ ...f, area }))}
          className="sm:w-56"
        />
      </div>

      {isError && <p className="text-sm text-danger">The role definitions could not be loaded. Try again shortly.</p>}
      {isPending && <p className="text-sm text-ink-soft">Loading the roles…</p>}

      {data && data.total === 0 && (
        <EmptyState icon={SearchX} title="No role matches">
          Try another search or area.
        </EmptyState>
      )}

      {data && data.total > 0 && (
        <>
          <p className="text-sm text-ink-soft">
            {data.total} {data.total === 1 ? 'role' : 'roles'}
          </p>
          <div className="grid gap-4 xl:grid-cols-2">
            {data.rows.map((r) => (
              <RoleCard key={r.id} role={r} />
            ))}
          </div>
        </>
      )}
    </div>
  )
}
