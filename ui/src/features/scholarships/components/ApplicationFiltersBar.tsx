import { FilterSelect } from '@/components/ui/FilterSelect'
import { SearchInput } from '@/components/ui/SearchInput'
import type { ApplicationQuery, ScholarshipCycle } from '../api/types'
import { APPLICATION_STATES, applicationStates } from '../model/enums'
import { MAX_SEARCH } from '../model/validation'

interface Props {
  filters: ApplicationQuery
  cycles: readonly ScholarshipCycle[]
  onChange: (change: Partial<ApplicationQuery>) => void
}

export function ApplicationFiltersBar({ filters, cycles, onChange }: Readonly<Props>) {
  const labels = new Map(cycles.map((cycle) => [cycle.id, cycle.label]))
  return (
    <div className="flex flex-col gap-3 md:flex-row">
      <SearchInput
        label="Search applications"
        value={filters.search}
        placeholder="Search by graduate or reference"
        maxLength={MAX_SEARCH}
        onChange={(search) => onChange({ search })}
      />
      <FilterSelect
        label="Cycle"
        allLabel="All cycles"
        value={filters.cycleId || 'all'}
        options={cycles.map((cycle) => cycle.id)}
        optionLabel={(id) => labels.get(id) ?? 'Another cycle'}
        onChange={(id) => onChange({ cycleId: id === 'all' ? '' : id })}
        className="md:w-44"
      />
      <FilterSelect
        label="State"
        allLabel="All states"
        value={filters.state || 'all'}
        options={APPLICATION_STATES}
        optionLabel={(state) => applicationStates[state].label}
        onChange={(state) => onChange({ state: state === 'all' ? '' : state })}
        className="md:w-52"
      />
    </div>
  )
}
