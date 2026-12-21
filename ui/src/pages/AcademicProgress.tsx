import { useState } from 'react'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { BookOpen, CircleHelp, Flag, History, Info } from 'lucide-react'
import { Table, type Column, type SortState } from '@/components/ui/Table'
import { Pagination } from '@/components/ui/Pagination'
import { SearchInput } from '@/components/ui/SearchInput'
import { FilterSelect } from '@/components/ui/FilterSelect'
import { StatusPill } from '@/components/ui/StatusPill'
import { StatTile } from '@/components/dashboard/StatTile'
import { BeneficiaryIdentity } from '@/components/beneficiary/BeneficiaryIdentity'
import { formatDate } from '@/lib/dates'
import { enrolmentStateStyles } from '@/lib/graduates'
import {
  currentState,
  fetchProgress,
  fetchProgressSummary,
  isSuperseded,
  observationStates,
  observationStateStyles,
  type CorrectionItem,
  type ProgressQuery,
  type ProgressRow,
} from '@/lib/academicProgress'
import { Button } from '@/components/ui/Button'

type Filters = Pick<ProgressQuery, 'search' | 'state'>

const defaultFilters: Filters = { search: '', state: 'all' }

const columns: Column<ProgressRow>[] = [
  { header: 'Graduate', sortKey: 'name', accessor: (r) => <BeneficiaryIdentity initials={r.initials} name={r.name} detail={r.graduateId} /> },
  {
    header: 'Course',
    sortKey: 'course',
    accessor: ({ enrolment }) => (
      <div>
        <p className="text-ink">{enrolment.course}</p>
        <p className="text-xs text-ink-soft">{enrolment.institution}</p>
        <StatusPill label={enrolment.state} tone={enrolmentStateStyles[enrolment.state]} />
      </div>
    ),
  },
  {
    header: 'Current Observation',
    sortKey: 'observation',
    accessor: (r) => (
      <div>
        <StatusPill label={currentState(r)} tone={observationStateStyles[currentState(r)]} />
        <p className="mt-1 text-xs text-ink-soft tabular-nums">
          {r.current ? `${r.current.period}, ${formatDate(r.current.effectiveDate)}` : 'No observation on record'}
        </p>
        {r.current && (
          <p className="text-xs text-ink-soft">
            {r.current.grade ? `Grade ${r.current.grade.value} (scale: ${r.current.grade.scale})` : 'No grade reported'}
          </p>
        )}
      </div>
    ),
  },
  {
    header: 'Follow-up',
    sortKey: 'followUp',
    accessor: (r) =>
      r.current?.followUp ? (
        <div>
          <p className="text-ink">{r.current.followUp.reason}</p>
          <p className="text-xs text-ink-soft">Owner: {r.current.followUp.owner}</p>
        </div>
      ) : (
        <span className="text-ink-soft">—</span>
      ),
  },
  {
    header: 'History',
    sortKey: 'history',
    accessor: (r) => {
      const corrections = r.history.filter((o) => o.correction).length
      return (
        <div className="text-xs text-ink-soft">
          <p className="text-sm text-ink">{r.history.length === 1 ? '1 observation' : `${r.history.length} observations`}</p>
          {corrections > 0 && <p className="text-warning">{corrections === 1 ? '1 correction' : `${corrections} corrections`}</p>}
        </div>
      )
    },
  },
]

function HistoryPanel({ row, onClose }: { row: ProgressRow; onClose: () => void }) {
  return (
    <section className="rounded-xl border border-line bg-surface p-4">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold text-ink">
            {row.name}, {row.enrolment.course}
          </h2>
          <p className="mt-1 text-xs text-ink-soft">Every observation on record, newest first. Corrections are added, never written over.</p>
        </div>
        <Button type="button" onClick={onClose} variant="link">
          Close
        </Button>
      </div>
      {row.history.length === 0 ? (
        <p className="mt-4 text-xs text-ink-soft">No observation on record. The state stays Unknown until one is added.</p>
      ) : (
        <ol className="mt-4 space-y-2.5 text-xs">
          {row.history.map((o) => (
            <li key={o.id} className={`rounded-lg border border-line p-3 ${isSuperseded(o) ? 'bg-surface-muted' : ''}`}>
              <div className="flex flex-wrap items-center gap-2">
                <StatusPill label={o.state} tone={observationStateStyles[o.state]} />
                <span className="font-medium text-ink">{o.period}</span>
                <span className="text-ink-soft tabular-nums">effective {formatDate(o.effectiveDate)}</span>
                {isSuperseded(o) && <span className="text-xs font-medium text-ink-soft">Superseded</span>}
              </div>
              <p className="mt-1 text-ink-soft">
                {o.grade ? `Grade ${o.grade.value} (scale: ${o.grade.scale})` : 'No grade reported'}
                {o.evidence && `. Evidence: ${o.evidence}`}
              </p>
              {o.correction && <p className="mt-1 text-warning">Correction: {o.correction.reason}</p>}
              <p className="mt-1 text-xs text-ink-soft tabular-nums">
                Recorded by {o.actor} on {formatDate(o.recordedAt)}
              </p>
            </li>
          ))}
        </ol>
      )}
    </section>
  )
}

function Corrections({ items }: { items: CorrectionItem[] }) {
  return (
    <section className="rounded-xl border border-line bg-surface p-4">
      <h2 className="text-sm font-semibold text-ink">Corrections</h2>
      <p className="mt-1 text-xs text-ink-soft">Each correction keeps the fact it replaced and gives a reason.</p>
      {items.length === 0 ? (
        <p className="mt-4 text-xs text-ink-soft">No corrections recorded.</p>
      ) : (
        <ul className="mt-4 space-y-2.5 text-xs">
          {items.map(({ row, correction, replaced }) => (
            <li key={correction.id}>
              <p className="font-medium text-ink">
                {row.name}, {row.enrolment.course}, {correction.period}
              </p>
              <p className="text-ink-soft">
                Grade {replaced.grade?.value ?? 'blank'} became {correction.grade?.value ?? 'blank'}: {correction.correction?.reason}
              </p>
              <p className="text-xs text-ink-soft tabular-nums">
                {correction.actor}, {formatDate(correction.recordedAt)}
              </p>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

export function AcademicProgress() {
  const [filters, setFilters] = useState<Filters>(defaultFilters)
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(10)
  const [sort, setSort] = useState<SortState | null>(null)
  const [selected, setSelected] = useState<ProgressRow | null>(null)

  const summary = useQuery({ queryKey: ['progress-summary'], queryFn: fetchProgressSummary })

  const query: ProgressQuery = { ...filters, page, pageSize, sort }
  const { data, isPending, isError, isPlaceholderData } = useQuery({
    queryKey: ['academic-progress', query],
    queryFn: () => fetchProgress(query),
    placeholderData: keepPreviousData,
  })

  const lastPage = Math.max(1, Math.ceil((data?.total ?? 0) / pageSize))
  if (data && !isPlaceholderData && page > lastPage) {
    setPage(lastPage)
  }

  const updateFilters = (next: Partial<Filters>) => {
    setFilters((current) => ({ ...current, ...next }))
    setPage(1)
  }

  const s = summary.data

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-ink">Academic progress</h1>
        <p className="text-sm text-ink-soft">Graduates' courses and the dated observations recorded against each one.</p>
      </div>

      {summary.isError && (
        <p role="alert" className="text-sm text-danger">Summary figures could not be loaded.</p>
      )}
      {s && (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <StatTile label="Courses in study" value={s.inStudy} hint="Active or on hold" icon={BookOpen} />
          <StatTile label="Needs follow-up" value={s.followUps} hint="Each with a reason and an owner" icon={Flag} />
          <StatTile label="Unknown" value={s.unknown} hint="Courses in study with no observation" icon={CircleHelp} />
          <StatTile label="Corrections" value={s.corrections.length} hint="Added beside the fact they replace" icon={History} />
        </div>
      )}

      <div className="flex items-start gap-2.5 rounded-xl bg-action/5 p-4 text-xs leading-relaxed text-ink-soft">
        <Info className="mt-0.5 size-4 shrink-0 text-action" aria-hidden="true" />
        <p>
          Observations are not a ranking. Grades keep their institution's scale and are never compared across institutions. An
          observation cannot be dated in the future, and a new course is a new enrolment. Select a course to see its history.
        </p>
      </div>

      {selected && <HistoryPanel row={selected} onClose={() => setSelected(null)} />}

      <div className="flex flex-col gap-3 md:flex-row">
        <SearchInput
          label="Search courses"
          value={filters.search}
          placeholder="Search by graduate, KH code or course"
          onChange={(search) => updateFilters({ search })}
        />
        <FilterSelect
          label="Current observation"
          allLabel="All observations"
          value={filters.state}
          options={observationStates}
          onChange={(state) => updateFilters({ state })}
          className="md:w-52"
        />
      </div>

      {isError ? (
        <p className="text-sm text-danger">Academic progress could not be loaded. Try again shortly.</p>
      ) : (
        <div className="space-y-4">
          <Table
            columns={columns}
            rows={data?.rows ?? []}
            rowKey={(r) => r.key}
            loading={isPending}
            emptyMessage="No courses match these filters."
            onRowClick={setSelected}
            sort={sort}
            onSortChange={(next) => {
              setSort(next)
              setPage(1)
            }}
          />
          <Pagination
            page={page}
            pageSize={pageSize}
            totalItems={data?.total ?? 0}
            onPageChange={setPage}
            onPageSizeChange={(size) => {
              setPageSize(size)
              setPage(1)
            }}
            itemLabel="courses"
          />
        </div>
      )}

      {s && <Corrections items={s.corrections} />}
    </div>
  )
}
