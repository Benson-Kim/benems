import { useEffect, useState } from 'react'
import { useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { Plus } from 'lucide-react'
import { Table, type Column, type SortState } from '@/components/ui/Table'
import { Pagination } from '@/components/ui/Pagination'
import { SearchInput } from '@/components/ui/SearchInput'
import { FilterSelect } from '@/components/ui/FilterSelect'
import { BeneficiaryForm } from '@/components/beneficiary/BeneficiaryForm'
import { ArchiveRecordModal, DeleteRecordModal, RecordsToggle, RowAction } from '@/components/ui/RecordActions'
import { ActionNotice } from '@/components/ui/ActionNotice'
import { deleteBeneficiary } from '@/lib/beneficiaryActions'
import { useRecordAction, type Notice } from '@/components/ui/useRecordAction'
import { BeneficiaryIdentity } from '@/components/beneficiary/BeneficiaryIdentity'
import { named, stacked } from '@/components/programme/cells'
import { BeneficiaryStatusBadge } from '@/components/beneficiary/BeneficiaryStatusBadge'
import { beneficiaryStatuses } from '@/lib/beneficiaryStatus'
import {
  archiveBeneficiary,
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

const columns: Column<BeneficiarySummary>[] = [
  {
    header: 'Beneficiary',
    sortKey: 'name',
    accessor: (b) => <BeneficiaryIdentity initials={b.initials} name={b.name} detail={b.id} />,
  },
  { header: 'School', sortKey: 'school', accessor: (b) => named(b.school, `${b.level} · ${b.county}`) },
  { header: 'Case Owner', sortKey: 'caseOwner', accessor: (b) => b.caseOwner },
  {
    header: 'Status',
    sortKey: 'status',
    accessor: (b) => stacked(<BeneficiaryStatusBadge status={b.status} />, `Last contact ${b.lastContact}`),
  },
]

export function BeneficiariesList() {
  const navigate = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()
  const { filters, page } = readBeneficiaryListParams(searchParams)
  const [pageSize, setPageSize] = useState(10)
  const [sort, setSort] = useState<SortState | null>(null)
  const [form, setForm] = useState<{ beneficiary?: BeneficiarySummary } | null>(null)
  const [deleting, setDeleting] = useState<BeneficiarySummary | null>(null)
  const [archiving, setArchiving] = useState<BeneficiarySummary | null>(null)
  const handedNotice = (useLocation().state as { notice?: Notice } | null)?.notice ?? null
  const { notice, setNotice, act } = useRecordAction(
    'This record changed since the list loaded. The list is now up to date, so try again.',
    handedNotice,
  )

  const actions: Column<BeneficiarySummary> = {
    header: 'Actions',
    accessor: (b) =>
      filters.archived ? (
        <div className="flex gap-1">
          <RowAction
            label="Restore"
            onClick={() => act(() => restoreBeneficiary(b.id, b.version), `${b.name} is restored to the current list.`)}
          />
          <RowAction label="Delete" danger onClick={() => setDeleting(b)} />
        </div>
      ) : (
        <div className="flex gap-1">
          <RowAction label="Edit" onClick={() => setForm({ beneficiary: b })} />
          <RowAction
            label="Archive"
            onClick={() => setArchiving(b)}
          />
        </div>
      ),
  }

  const query: BeneficiaryListQuery = { ...filters, page, pageSize, sort }
  const { data, isPending, isPlaceholderData } = useQuery({
    queryKey: ['beneficiaries', query],
    queryFn: () => fetchBeneficiaries(query),
    placeholderData: keepPreviousData,
  })

  const lastPage = Math.max(1, Math.ceil((data?.total ?? 0) / pageSize))
  useEffect(() => {
    if (!data || isPlaceholderData || page <= lastPage) return
    setSearchParams(beneficiaryListParams(readBeneficiaryListParams(searchParams).filters, lastPage), { replace: true })
  }, [data, isPlaceholderData, page, lastPage, searchParams, setSearchParams])

  const updateFilters = (next: Partial<BeneficiaryListFilters>, nextPage = 1) =>
    setSearchParams(beneficiaryListParams({ ...filters, ...next }, nextPage), { replace: next.search !== undefined })

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-ink">{filters.archived ? 'Archived beneficiaries' : 'Beneficiaries'}</h1>
          <p className="text-sm text-ink-soft">
            {filters.archived
              ? 'Restore a record, or delete it for good.'
              : 'Search and open beneficiary profiles.'}
          </p>
        </div>
        <Button variant="primary" onClick={() => setForm({})}>
          <Plus className="size-4" aria-hidden="true" />
          Add beneficiary
        </Button>
      </div>

      <RecordsToggle archived={filters.archived} onChange={(archived) => updateFilters({ archived })} />

      <ActionNotice notice={notice} />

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
          allLabel="All schools"
          value={filters.school}
          options={beneficiarySchools}
          onChange={(school) => updateFilters({ school })}
          className="md:w-64"
        />
      </div>

      <div className="space-y-4">
        <Table
          columns={[...columns, actions]}
          rows={data?.rows ?? []}
          rowKey={(b) => b.id}
          loading={isPending}
          emptyMessage={filters.archived ? 'No archived beneficiaries match these filters.' : 'No beneficiaries match these filters.'}
          onRowClick={(b) => navigate(`/beneficiaries/${b.id}`)}
          sort={sort}
          onSortChange={(next) => {
            setSort(next)
            if (page > 1) updateFilters({})
          }}
        />
        <Pagination
          page={page}
          pageSize={pageSize}
          totalItems={data?.total ?? 0}
          onPageChange={(next) => updateFilters({}, next)}
          onPageSizeChange={(s) => {
            setPageSize(s)
            updateFilters({})
          }}
          itemLabel="beneficiaries"
        />
      </div>

      {form && (
        <BeneficiaryForm
          beneficiary={form.beneficiary}
          onClose={() => setForm(null)}
          onSaved={(saved) => {
            setForm(null)
            setNotice({ tone: 'status', text: form.beneficiary ? `${saved.name} is saved.` : `${saved.name} is added as ${saved.id}.` })
          }}
        />
      )}

      <ArchiveRecordModal
        record={archiving}
        onClose={() => setArchiving(null)}
        onConfirm={(b, reason) =>
          void act(() => archiveBeneficiary(b.id, b.version, reason), `${b.name} is archived.`, {
            run: (r) => restoreBeneficiary(r.id, r.version),
            done: `${b.name} is restored to the current list.`,
          })
        }
      />

      <DeleteRecordModal
        record={deleting}
        onClose={() => setDeleting(null)}
        onConfirm={(b) => void act(() => deleteBeneficiary(b.id, b.version), `${b.name} is deleted.`)}
      />
    </div>
  )
}
