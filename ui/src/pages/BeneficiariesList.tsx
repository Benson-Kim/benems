import { useEffect, useEffectEvent, useState } from 'react'
import { useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import { currentLocationTarget, readHandedNotice } from '@/lib/routeState'
import { useQuery } from '@tanstack/react-query'
import { Plus } from 'lucide-react'
import { Table, type Column, type SortState } from '@/components/ui/Table'
import { Pagination } from '@/components/ui/Pagination'
import { SearchInput } from '@/components/ui/SearchInput'
import { FilterSelect } from '@/components/ui/FilterSelect'
import { BeneficiaryForm } from '@/components/beneficiary/BeneficiaryForm'
import { ArchiveRecordModal, DeleteRecordModal, RecordsToggle, RowAction } from '@/components/ui/RecordActions'
import { ActionNotice } from '@/components/ui/ActionNotice'
import { deleteBeneficiary } from '@/lib/beneficiaryActions'
import { useRecordAction } from '@/components/ui/useRecordAction'
import { BeneficiaryIdentity } from '@/components/beneficiary/BeneficiaryIdentity'
import { named, stacked } from '@/components/programme/cells'
import { BeneficiaryStatusBadge } from '@/components/beneficiary/BeneficiaryStatusBadge'
import { beneficiaryStatuses } from '@/lib/beneficiaryStatus'
import { isServerApiMode } from '@/lib/apiMode'
import { NO_CONTACT } from '@/features/beneficiaries/serverBeneficiaries'
import { can } from '@/lib/permissions'
import { useServerSchoolChoices } from '@/features/schools/serverSchools'
import { beneficiaryQueryKeys } from '@/features/beneficiaries/beneficiaryQueryKeys'
import { errorText } from '@/lib/errors'
import { useKeyedIdempotency } from '@/lib/idempotency'
import { useSignedInUser } from '@/lib/session'
import {
  archiveBeneficiary,
  beneficiaryCode,
  beneficiaryColleges,
  beneficiaryListParams,
  beneficiarySchools,
  beneficiaryStages,
  fetchBeneficiaries,
  readBeneficiaryListParams,
  restoreBeneficiary,
  type BeneficiaryListFilters,
  type BeneficiaryListQuery,
  type BeneficiarySummary,
} from '@/lib/beneficiaryList'
import { Button } from '@/components/ui/Button'



const sortableColumns: Column<BeneficiarySummary>[] = [
  {
    header: 'Beneficiary',
    sortKey: 'name',
    accessor: (b) => <BeneficiaryIdentity initials={b.initials} name={b.name} detail={beneficiaryCode(b)} />,
  },
  { header: 'School', sortKey: 'school', accessor: (b) => named(b.school, [b.level, b.county].filter(Boolean).join(' · ')) },
  { header: 'Case Owner', sortKey: 'caseOwner', accessor: (b) => b.caseOwner },
  {
    header: 'Status',
    sortKey: 'status',
    accessor: (b) => stacked(<BeneficiaryStatusBadge status={b.status} />, b.lastContact === NO_CONTACT ? NO_CONTACT : `Last contact ${b.lastContact}`),
  },
]

// The server returns the newest records first; ordering one page of them would look like ordering the list
const columns = isServerApiMode ? sortableColumns.map((column) => ({ ...column, sortKey: undefined })) : sortableColumns

export function BeneficiariesList() {
  const navigate = useNavigate()
  const user = useSignedInUser()
  const canManage = can(user, 'beneficiary.edit')
  const canDelete = !isServerApiMode && can(user, 'beneficiary.delete')
  const { choices: serverChoices } = useServerSchoolChoices()
  const schools: readonly string[] = serverChoices?.schools ?? (isServerApiMode ? [] : beneficiarySchools)
  const colleges: readonly string[] = serverChoices?.colleges ?? (isServerApiMode ? [] : beneficiaryColleges)
  const schoolsFor = (stage: BeneficiaryListFilters['stage']) =>
    stage === 'College student' ? colleges : stage === 'Secondary student' ? schools : [...schools, ...colleges]

  const [searchParams, setSearchParams] = useSearchParams()
  const { filters, page } = readBeneficiaryListParams(searchParams)
  const [pageSize, setPageSize] = useState(10)
  const [sort, setSort] = useState<SortState | null>(null)
  const [form, setForm] = useState<{ beneficiary?: BeneficiarySummary } | null>(null)
  const [deleting, setDeleting] = useState<BeneficiarySummary | null>(null)
  const [archiving, setArchiving] = useState<BeneficiarySummary | null>(null)
  const location = useLocation()
  const handedNotice = readHandedNotice(location.state)
  const hasHandedNotice = Boolean(handedNotice)
  const { notice, setNotice, act, busy } = useRecordAction(
    'This record changed since the list loaded. The list is now up to date, so try again.',
    handedNotice,
    beneficiaryQueryKeys,
  )
  const { sendOnce } = useKeyedIdempotency()
  const restore = (b: Pick<BeneficiarySummary, 'id' | 'version'>) =>
    sendOnce(['restore', b.id, b.version], (idempotencyKey) => restoreBeneficiary(b.id, b.version, { idempotencyKey }))
  const clearHandedNotice = useEffectEvent(() => {
    void navigate(currentLocationTarget(location), { replace: true, state: null })
  })

  const actions: Column<BeneficiarySummary> = {
    header: 'Actions',
    accessor: (b) =>
      filters.archived ? (
        <div className="flex gap-1">
          {canManage && (
            <RowAction
              label="Restore"
              disabled={busy}
              onClick={() => void act(() => restore(b), `${b.name} is restored to the current list.`)}
            />
          )}
          {canDelete && <RowAction label="Delete" danger disabled={busy} onClick={() => setDeleting(b)} />}
        </div>
      ) : (
        <div className="flex gap-1">
          {canManage && <RowAction label="Edit" onClick={() => setForm({ beneficiary: b })} />}
          {canManage && <RowAction label="Archive" disabled={busy} onClick={() => setArchiving(b)} />}
        </div>
      ),
  }

  const query: BeneficiaryListQuery = { ...filters, page, pageSize, sort }
  const { data, isPending, isError, error, isPlaceholderData, refetch } = useQuery({
    queryKey: ['beneficiaries', query],
    queryFn: ({ signal }) => fetchBeneficiaries(query, signal),
    placeholderData: (prev, prevQuery) => ((prevQuery?.queryKey[1] as BeneficiaryListQuery | undefined)?.archived === query.archived ? prev : undefined),
  })

  const hasData = Boolean(data)
  const lastPage = Math.max(1, Math.ceil((data?.total ?? 0) / pageSize))
  const shouldClampPage = hasData && !isPlaceholderData && page > lastPage
  const clampPageTo = useEffectEvent((nextPage: number) => {
    setSearchParams((prev) => beneficiaryListParams(readBeneficiaryListParams(prev).filters, nextPage), { replace: true })
  })
  useEffect(() => {
    if (shouldClampPage) clampPageTo(lastPage)
    else if (hasHandedNotice) clearHandedNotice()
  }, [shouldClampPage, lastPage, hasHandedNotice])

  const schoolOptions = schoolsFor(filters.stage)

  const hasActiveFilters =
    filters.search.trim().length > 0 ||
    filters.stage !== 'all' ||
    filters.status !== 'all' ||
    filters.school !== 'all'

  const updateFilters = (next: Partial<BeneficiaryListFilters>, nextPage = 1, replace = next.search !== undefined) => {
    const merged: BeneficiaryListFilters = { ...filters, ...next }
    if (next.stage !== undefined && merged.school !== 'all') {
      if (!schoolsFor(next.stage).includes(merged.school)) merged.school = 'all'
    }
    const nextParams = beneficiaryListParams(merged, nextPage)
    if (nextParams.toString() === searchParams.toString()) return
    setSearchParams(nextParams, { replace })
  }

  const tableColumns = canManage || canDelete ? [...columns, actions] : columns

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-ink">{filters.archived ? 'Archived beneficiaries' : 'Beneficiaries'}</h1>
          <p className="text-sm text-ink-soft">
            {filters.archived
              ? isServerApiMode
                ? 'Restore a record to work on it again.'
                : 'Restore a record, or delete it for good.'
              : 'Search and open beneficiary profiles.'}
          </p>
        </div>
        {canManage && (
          <Button variant="primary" onClick={() => setForm({})}>
            <Plus className="size-4" aria-hidden="true" />
            Add beneficiary
          </Button>
        )}
      </div>

      <RecordsToggle archived={filters.archived} onChange={(archived) => updateFilters({ archived })} />

      <ActionNotice notice={notice} />

      {isError && (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-bad/30 bg-bad/5 px-4 py-3 text-sm text-ink"
        >
          <span>{errorText(error, 'Could not load beneficiaries. Check your connection and try again.')}</span>
          <Button variant="secondary" size="sm" onClick={() => void refetch()}>
            Retry
          </Button>
        </div>
      )}

      <div className="flex flex-col gap-3 md:flex-row">
        <SearchInput
          label="Search beneficiaries"
          value={filters.search}
          placeholder="Search by name or beneficiary ID"
          onChange={(search) => updateFilters({ search })}
        />
        <FilterSelect
          label="Stage"
          allLabel="All stages"
          value={filters.stage}
          options={beneficiaryStages}
          onChange={(stage) => updateFilters({ stage })}
          className="md:w-48"
        />
        <FilterSelect
          label="Status"
          allLabel="All statuses"
          value={filters.status}
          options={beneficiaryStatuses}
          onChange={(status) => updateFilters({ status })}
          className="md:w-56"
        />
        <FilterSelect
          label="School"
          allLabel={filters.stage === 'College student' ? 'All colleges' : 'All schools'}
          value={filters.school}
          options={schoolOptions}
          onChange={(school) => updateFilters({ school })}
          className="md:w-64"
        />
        {hasActiveFilters && (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="shrink-0 self-start md:self-center"
            onClick={() => updateFilters({ search: '', stage: 'all', status: 'all', school: 'all' })}
          >
            Clear filters
          </Button>
        )}
      </div>

      <div className="space-y-4">
        <Table
          columns={tableColumns}
          rows={data?.rows ?? []}
          rowKey={(b) => b.id}
          loading={isPending}
          emptyMessage={filters.archived ? 'No archived beneficiaries match these filters.' : 'No beneficiaries match these filters.'}
          onRowClick={(b) => navigate(`/beneficiaries/${encodeURIComponent(b.id)}`)}
          sort={sort}
          onSortChange={(next) => {
            setSort(next)
            if (page > 1) updateFilters({}, 1, true)
          }}
        />
        <Pagination
          page={page}
          pageSize={pageSize}
          totalItems={data?.total ?? 0}
          hasMore={data?.more}
          onPageChange={(next) => {
            if (next !== page) updateFilters({}, next)
          }}
          onPageSizeChange={(s) => {
            setPageSize(s)
            if (page > 1) updateFilters({}, 1, true)
          }}
          itemLabel="beneficiaries"
        />
      </div>

      {form && (
        <BeneficiaryForm
          key={form.beneficiary?.id ?? 'new'}
          beneficiary={form.beneficiary}
          onClose={() => setForm(null)}
          onSaved={(saved) => {
            setForm(null)
            setNotice({ tone: 'status', text: form.beneficiary ? `${saved.name} is saved.` : `${saved.name} is added as ${beneficiaryCode(saved)}.` })
          }}
        />
      )}

      <ArchiveRecordModal
        record={archiving}
        busy={busy}
        onClose={() => setArchiving(null)}
        refusal={notice?.tone === 'alert' ? notice.text : null}
        onConfirm={(b, reason) => {
          const archive = () =>
            sendOnce(['archive', b.id, b.version, reason], (idempotencyKey) => archiveBeneficiary(b.id, b.version, reason, { idempotencyKey }))
          return act(archive, `${b.name} is archived.`, { run: restore, done: `${b.name} is restored to the current list.` })
        }}
      />

      <DeleteRecordModal
        record={deleting}
        busy={busy}
        onClose={() => setDeleting(null)}
        onConfirm={(b) => void act(() => deleteBeneficiary(b.id, b.version), `${b.name} is deleted.`)}
      />
    </div>
  )
}
