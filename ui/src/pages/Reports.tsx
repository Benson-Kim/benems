import { useState } from 'react'
import { keepPreviousData, useMutation, useQuery } from '@tanstack/react-query'
import { Activity, Download, FileBarChart, FileX, Users } from 'lucide-react'
import { Table, type Column } from '@/components/ui/Table'
import { Pagination } from '@/components/ui/Pagination'
import { SearchInput } from '@/components/ui/SearchInput'
import { FilterSelect } from '@/components/ui/FilterSelect'
import { StatTile } from '@/components/dashboard/StatTile'
import { downloadCsv } from '@/lib/csv'
import { currentTerm } from '@/lib/educationProgress'
import { asOfDate } from '@/lib/engagement'
import { formatDate } from '@/lib/dates'
import { fetchReportFile, fetchReports, fetchReportSummary, reportAreas, type ReportQuery, type ReportRow } from '@/lib/reports'

type Filters = Pick<ReportQuery, 'search' | 'area'>

const defaultFilters: Filters = { search: '', area: 'all' }

function DownloadReport({ report }: { report: ReportRow }) {
  const download = useMutation({
    mutationFn: async () => {
      const file = await fetchReportFile(report.id)
      if (!file) throw new Error(`Report ${report.id} not found`)
      downloadCsv(file.fileName, file.csv)
    },
  })
  return (
    <div className="flex items-center justify-end gap-3">
      {download.isError && <span className="text-xs text-danger">Download failed</span>}
      <button
        type="button"
        onClick={() => download.mutate()}
        disabled={download.isPending}
        aria-label={`Download ${report.name} as CSV`}
        className="flex items-center gap-1.5 rounded-lg border border-line bg-surface px-3 py-2 text-sm font-medium text-ink hover:bg-surface-muted disabled:cursor-not-allowed disabled:text-ink-soft"
      >
        <Download className="size-4" />
        CSV
      </button>
    </div>
  )
}

const columns: Column<ReportRow>[] = [
  {
    header: 'Report',
    accessor: (r) => (
      <div className="max-w-md whitespace-normal">
        <p className="font-semibold text-ink">{r.name}</p>
        <p className="text-xs text-ink-soft">{r.description}</p>
      </div>
    ),
  },
  { header: 'Area', accessor: (r) => r.area },
  { header: 'Period', accessor: (r) => <span className="whitespace-nowrap">{r.period}</span> },
  { header: 'Records', accessor: (r) => <span className="tabular-nums">{r.records}</span>, align: 'right' },
  { header: 'Download', accessor: (r) => <DownloadReport report={r} />, align: 'right' },
]

export function Reports() {
  const [filters, setFilters] = useState<Filters>(defaultFilters)
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(10)

  const summary = useQuery({ queryKey: ['report-summary'], queryFn: fetchReportSummary })

  const query: ReportQuery = { ...filters, page, pageSize }
  const { data, isPending, isError } = useQuery({
    queryKey: ['reports', query],
    queryFn: () => fetchReports(query),
    placeholderData: keepPreviousData,
  })

  const updateFilters = (next: Partial<Filters>) => {
    setFilters((current) => ({ ...current, ...next }))
    setPage(1)
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-ink">Reports</h1>
        <p className="text-sm text-ink-soft">Standard reports on programme data, ready to download as CSV.</p>
      </div>

      {summary.data && (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <StatTile
            label="Reports available"
            value={summary.data.total}
            hint={`Across ${summary.data.areas} areas`}
            icon={FileBarChart}
          />
          <StatTile label="Beneficiaries" value={summary.data.beneficiaries} hint="In the roster report" icon={Users} />
          <StatTile
            label="Engagements logged"
            value={summary.data.engagements}
            hint={`To ${formatDate(asOfDate)}`}
            icon={Activity}
          />
          <StatTile label="Report cards missing" value={summary.data.reportCardsMissing} hint={currentTerm} icon={FileX} />
        </div>
      )}

      <div className="flex flex-col gap-3 md:flex-row">
        <SearchInput
          label="Search reports"
          value={filters.search}
          placeholder="Search by report name or contents"
          onChange={(search) => updateFilters({ search })}
        />
        <FilterSelect
          label="Area"
          allLabel="All areas"
          value={filters.area}
          options={reportAreas}
          onChange={(area) => updateFilters({ area })}
          className="md:w-52"
        />
      </div>

      {isError ? (
        <p className="text-sm text-danger">Reports could not be loaded. Try again shortly.</p>
      ) : (
        <div className="space-y-4">
          <Table
            columns={columns}
            rows={data?.rows ?? []}
            rowKey={(r) => r.id}
            loading={isPending}
            emptyMessage="No reports match these filters."
          />
          <Pagination
            page={page}
            pageSize={pageSize}
            totalItems={data?.total ?? 0}
            onPageChange={setPage}
            onPageSizeChange={(s) => {
              setPageSize(s)
              setPage(1)
            }}
            itemLabel="reports"
          />
        </div>
      )}
    </div>
  )
}
