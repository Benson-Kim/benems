import { useCallback, useMemo, useState } from 'react'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { Activity, FileBarChart, FileX, Users } from 'lucide-react'
import { Table, type Column, type SortState } from '@/components/ui/Table'
import { Pagination } from '@/components/ui/Pagination'
import { SearchInput } from '@/components/ui/SearchInput'
import { FilterSelect } from '@/components/ui/FilterSelect'
import { StatTile } from '@/components/dashboard/StatTile'
import { downloadAs, type DownloadFormat } from '@/lib/download'
import { DownloadMenu } from '@/components/ui/DownloadMenu'
import { can } from '@/lib/permissions'
import { useSignedInUser } from '@/lib/session'
import { reportMenu, type RequestDownload } from './reportMenu'
import { currentTerm } from '@/lib/educationProgress'
import { asOfDate } from '@/lib/engagement'
import { isServerApiMode } from '@/lib/apiMode'
import { formatDate } from '@/lib/dates'
import { useStepUpGate } from '@/components/auth/useStepUpGate'
import { StepUpRequiredError, UserFacingError } from '@/lib/errors'
import { useSubmitLock } from '@/lib/useSubmitLock'
import { fetchReportFile, fetchReports, fetchReportSummary, reportAreas, type ReportQuery, type ReportRow } from '@/lib/reports'
import { ServerReports } from './ServerReports'

type Filters = Pick<ReportQuery, 'search' | 'area'>

const defaultFilters: Filters = { search: '', area: 'all' }

async function downloadReport(id: string, format: DownloadFormat) {
  const file = await fetchReportFile(id)
  if (!file) throw new Error(`Report ${id} not found`)
  downloadAs(file, format)
}

const reportColumns = (requestDownload: RequestDownload, disabled: boolean): Column<ReportRow>[] => [
  {
    header: 'Report',
    sortKey: 'name',
    accessor: (r) => (
      <div className="max-w-md whitespace-normal">
        <p className="font-semibold text-ink">{r.name}</p>
        <p className="text-xs text-ink-soft">{r.description}</p>
      </div>
    ),
  },
  { header: 'Area', sortKey: 'area', accessor: (r) => r.area },
  { header: 'Period', sortKey: 'period', accessor: (r) => <span className="whitespace-nowrap">{r.period}</span> },
  { header: 'Records', sortKey: 'records', accessor: (r) => <span className="tabular-nums">{r.records}</span>, align: 'right' },
  {
    header: 'Download',
    accessor: (r) => <DownloadMenu onPick={(format) => requestDownload(r, format)} disabled={disabled} />,
    align: 'right',
  },
]

function DemoReports() {
  const user = useSignedInUser()
  const canExport = can(user, 'export.request', { grantExpiresAt: user.grantExpiresAt })
  const { requireStepUp, modal: stepUpModal } = useStepUpGate('download this report')
  const { run, busy } = useSubmitLock()
  const [downloadError, setDownloadError] = useState<string | null>(null)
  // One locked path for the Download column and the row menu, so both go through step-up the same way
  const requestReportDownload = useCallback<RequestDownload>(
    (report, format) => {
      if (!canExport) return
      requireStepUp(() =>
        run(async () => {
          setDownloadError(null)
          try {
            await downloadReport(report.id, format)
          } catch (err) {
            if (err instanceof StepUpRequiredError) throw err
            setDownloadError(err instanceof UserFacingError ? err.message : 'The report could not be downloaded.')
          }
        }),
      )
    },
    [canExport, requireStepUp, run],
  )
  const columns = useMemo(() => reportColumns(requestReportDownload, !canExport || busy), [requestReportDownload, canExport, busy])
  const rowMenu = useMemo(() => reportMenu(requestReportDownload), [requestReportDownload])
  const [filters, setFilters] = useState<Filters>(defaultFilters)
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(10)
  const [sort, setSort] = useState<SortState | null>(null)

  const summary = useQuery({ queryKey: ['report-summary'], queryFn: fetchReportSummary })

  const query: ReportQuery = { ...filters, page, pageSize, sort }
  const { data, isPending, isError, isPlaceholderData } = useQuery({
    queryKey: ['reports', query],
    queryFn: () => fetchReports(query),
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

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-ink">Reports</h1>
        <p className="text-sm text-ink-soft">Standard reports on programme data, ready to download as PDF, CSV or JSON.</p>
      </div>

      {summary.isError && (
        <p role="alert" className="text-sm text-danger">Summary figures could not be loaded.</p>
      )}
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

      {downloadError && (
        <p role="alert" className="text-sm text-danger">
          {downloadError}
        </p>
      )}

      {isError ? (
        <p className="text-sm text-danger">Reports could not be loaded. Try again shortly.</p>
      ) : (
        <div className="space-y-4">
          <Table
            columns={columns}
            rows={data?.rows ?? []}
            rowKey={(r) => r.id}
            rowMenu={canExport ? rowMenu : undefined}
            loading={isPending}
            emptyMessage="No reports match these filters."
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
            onPageSizeChange={(s) => {
              setPageSize(s)
              setPage(1)
            }}
            itemLabel="reports"
          />
        </div>
      )}
      {stepUpModal}
    </div>
  )
}

export function Reports() {
  return isServerApiMode ? <ServerReports /> : <DemoReports />
}
