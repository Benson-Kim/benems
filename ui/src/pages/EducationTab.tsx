import { useMemo, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import {
  TrendingUp,
  Filter,
  Upload,
  MoreVertical,
  Eye,
  Pencil,
  Plus,
  UploadCloud,
  FileEdit,
  Trash2,
  Info,
} from 'lucide-react'
import { Table, type Column } from '@/components/ui/Table'
import { Pagination } from '@/components/ui/Pagination'
import { useTableSort } from '@/components/ui/useTableSort'
import { Menu, type MenuItem } from '@/components/ui/Menu'
import { Select } from '@/components/ui/Select'
import { DownloadMenu } from '@/components/ui/DownloadMenu'
import { countText } from '@/lib/counted'
import { downloadAs, fileSlug, type DownloadFormat } from '@/lib/download'
import { useStepUpGate } from '@/components/auth/useStepUpGate'
import { DeleteRecordModal } from '@/components/education/DeleteRecordModal'
import { ImportDataModal } from '@/components/education/ImportDataModal'
import { gradeScale } from '@/lib/educationData'
import { ReasonModal } from '@/components/ui/RecordActions'
import { useKeyedIdempotency } from '@/lib/idempotency'
import { isServerApiMode } from '@/lib/apiMode'
import { removeAcademicRecord } from '@/features/education/educationRecords'
import { addAcademicRecord, listAcademicRecords, makeEducationId, useEducationStoreVersion } from '@/lib/educationStore'
import { beneficiaryContext, keepsProfileExtras } from '@/lib/beneficiaryProfileStore'
import { can, canAccessSection } from '@/lib/permissions'
import { useSignedInUser } from '@/lib/session'
import { named, stacked } from '@/components/programme/cells'
import { gradePointsText, positionText, type AcademicRecord } from '@/lib/educationTypes'
import { Button, IconButton } from '@/components/ui/Button'
import { formatDate, localTodayIso } from '@/lib/dates'
import { StepUpRequiredError, UserFacingError } from '@/lib/errors'
import { dayTimestamp, gradeRank } from '@/lib/sort'

const educationDataColumns: Column<AcademicRecord>[] = [
  { header: 'Period', accessor: (r) => named(`${r.academicYear}, ${r.term}`, r.level), sortValue: (r) => `${r.academicYear}, ${r.term}` },
  { header: 'Subjects Recorded', accessor: (r) => r.subjectsRecorded, sortValue: (r) => r.subjectsRecorded },
  { header: 'Average Grade', accessor: (r) => r.averageGrade, sortValue: (r) => gradeRank(r.averageGrade) },
  { header: 'Grade Points', accessor: gradePointsText, sortValue: (r) => r.gradePoints },
  { header: 'Position', accessor: positionText, sortValue: (r) => r.position || null },
  { header: 'Recorded', accessor: (r) => stacked(r.recordedBy, r.recordDate), sortValue: (r) => dayTimestamp(r.recordDate) },
]

export function EducationTab({
  beneficiaryId,
  beneficiaryName,
  readOnly = false,
}: {
  beneficiaryId: string
  beneficiaryName: string
  readOnly?: boolean
}) {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const user = useSignedInUser()
  const invalidateEducationQueries = () => {
    if (beneficiaryId) void queryClient.invalidateQueries({ queryKey: ['beneficiary', beneficiaryId] })
    void queryClient.invalidateQueries({ queryKey: ['education-progress'] })
    void queryClient.invalidateQueries({ queryKey: ['education-summary'] })
    void queryClient.invalidateQueries({ queryKey: ['academic-progress'] })
    void queryClient.invalidateQueries({ queryKey: ['progress-summary'] })
    void queryClient.invalidateQueries({ queryKey: ['dashboard-summary'] })
  }
  const canViewEducation = canAccessSection(user, 'Education')
  const scope = beneficiaryContext(beneficiaryId)
  const canExport = can(user, 'export.request', { grantExpiresAt: user.grantExpiresAt })
  const canEdit = !readOnly && can(user, 'beneficiary.edit', scope)
  const canRecord = !readOnly && can(user, 'education.record', scope)

  const storeVersion = useEducationStoreVersion()
  const records = useMemo(() => {
    void storeVersion
    void user
    return listAcademicRecords(beneficiaryId)
  }, [beneficiaryId, storeVersion, user])
  const [saving, setSaving] = useState(false)
  const { sendOnce } = useKeyedIdempotency()
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(10)
  const [deleteTarget, setDeleteTarget] = useState<AcademicRecord | null>(null)
  const [importOpen, setImportOpen] = useState(false)
  const [filterOpen, setFilterOpen] = useState(false)
  const [yearFilter, setYearFilter] = useState('all')
  const [termFilter, setTermFilter] = useState('all')
  const [actionError, setActionError] = useState<string | null>(null)
  const stepUp = useStepUpGate('export this academic history')

  const [prevBeneficiaryId, setPrevBeneficiaryId] = useState(beneficiaryId)
  if (beneficiaryId !== prevBeneficiaryId) {
    setPrevBeneficiaryId(beneficiaryId)
    setPage(1)
    setYearFilter('all')
    setTermFilter('all')
    setFilterOpen(false)
    setDeleteTarget(null)
    setImportOpen(false)
    setActionError(null)
  }

  const years = useMemo(
    () => Array.from(new Set(records.map((r) => r.academicYear))).sort().reverse(),
    [records],
  )
  const terms = useMemo(
    () => Array.from(new Set(records.map((r) => r.term))),
    [records],
  )

  const activeYearFilter = yearFilter === 'all' || years.includes(yearFilter) ? yearFilter : 'all'
  const activeTermFilter = termFilter === 'all' || terms.includes(termFilter) ? termFilter : 'all'
  const activeFilterCount = Number(activeYearFilter !== 'all') + Number(activeTermFilter !== 'all')

  const filteredRecords = useMemo(
    () =>
      records.filter(
        (r) =>
          (activeYearFilter === 'all' || r.academicYear === activeYearFilter) &&
          (activeTermFilter === 'all' || r.term === activeTermFilter),
      ),
    [records, activeYearFilter, activeTermFilter],
  )

  const navState = { beneficiaryId }
  const beneficiaryQuery = beneficiaryId ? `?beneficiary=${encodeURIComponent(beneficiaryId)}` : ''

  const actionsFor = (r: AcademicRecord): MenuItem[] => {
    const items: MenuItem[] = []
    if (canViewEducation) {
      items.push({ label: 'View Details', icon: Eye, onClick: () => navigate(`/education/${encodeURIComponent(r.id)}${beneficiaryQuery}`, { state: navState }) })
    }
    if (canEdit) {
      items.push({ label: 'Edit Record', icon: Pencil, onClick: () => navigate(`/education/${encodeURIComponent(r.id)}/edit${beneficiaryQuery}`, { state: navState }) })
    }
    if (canRecord) {
      if (keepsProfileExtras) items.push(
        { label: 'Upload Report Card', icon: UploadCloud, onClick: () => navigate(`/education/${encodeURIComponent(r.id)}/upload-report-card${beneficiaryQuery}`, { state: navState }) },
      )
      items.push(
        { label: 'Add Observation', icon: FileEdit, onClick: () => navigate(`/education/${encodeURIComponent(r.id)}/observations/new${beneficiaryQuery}`, { state: navState }) },
      )
    }
    if (canEdit) {
      items.push({ label: isServerApiMode ? 'Withdraw Record' : 'Delete Record', icon: Trash2, onClick: () => setDeleteTarget(r), variant: 'danger', divider: true })
    }
    return items
  }

  const columns: Column<AcademicRecord>[] = [
    ...educationDataColumns,
    {
      header: '',
      align: 'right',
      accessor: (r) => (
        <Menu
          trigger={
            <IconButton aria-label="Record actions">
              <MoreVertical className="size-4" />
            </IconButton>
          }
          items={actionsFor(r)}
        />
      ),
    },
  ]
  const sorting = useTableSort(filteredRecords, columns, () => setPage(1))
  const safePage = Math.min(Math.max(1, page), Math.max(1, Math.ceil(filteredRecords.length / pageSize)))
  if (safePage !== page) setPage(safePage)
  const start = (safePage - 1) * pageSize
  const visible = sorting.ordered.slice(start, start + pageSize)

  const remove = async (record: AcademicRecord, reason: string): Promise<boolean> => {
    if (!canEdit || saving) return false
    setSaving(true)
    try {
      await sendOnce([record.id, record.version, reason], (key) => removeAcademicRecord(beneficiaryId, record, reason, key))
      setActionError(null)
      invalidateEducationQueries()
      return true
    } catch (err) {
      setActionError(err instanceof UserFacingError ? err.message : 'Unable to remove this academic record.')
      return false
    } finally {
      setSaving(false)
    }
  }

  const exportDoc = () => ({
    title: `Academic Performance History: ${beneficiaryName}`,
    subtitle: countText(sorting.ordered.length, 'record', 'records'),
    fileBase: `academic-history-${fileSlug(beneficiaryName)}`,
    table: {
      header: ['Academic Year', 'Term', 'Level', 'Subjects Recorded', 'Average Grade', 'Grade Points', 'Position', 'Class Size', 'Recorded By', 'Record Date'],
      rows: sorting.ordered.map((r) => [
        r.academicYear,
        r.term,
        r.level,
        r.subjectsRecorded,
        r.averageGrade,
        gradePointsText(r),
        r.position || '',
        r.totalInClass || '',
        r.recordedBy,
        r.recordDate,
      ]),
    },
  })

  const exportHistory = (format: DownloadFormat) =>
    stepUp.requireStepUp(() => {
      setActionError(null)
      try {
        downloadAs(exportDoc(), format)
      } catch (err) {
        if (err instanceof StepUpRequiredError) throw err
        setActionError(err instanceof UserFacingError ? err.message : 'The academic history could not be exported.')
      }
    })

  return (
    <div className="space-y-4 rounded-xl border border-line bg-surface p-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2.5">
          <span className="flex size-9 items-center justify-center rounded-lg bg-action/10 text-action">
            <TrendingUp className="size-4" />
          </span>
          <div>
            <h2 className="text-sm font-semibold text-ink">Academic Performance History</h2>
            <p className="text-sm text-ink-soft">All academic records for {beneficiaryName}.</p>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          {canEdit && (
            <Button onClick={() => navigate(`/education/new${beneficiaryQuery}`, { state: navState })}>
              <Plus className="size-4" /> Add Record
            </Button>
          )}
          {canEdit && keepsProfileExtras && (
            <Button onClick={() => setImportOpen(true)}>
              <Upload className="size-4" /> Import Data
            </Button>
          )}
          <Button type="button" onClick={() => setFilterOpen((v) => !v)}>
            <Filter className="size-4" aria-hidden="true" /> Filter
            {activeFilterCount > 0 && (
              <span className="flex h-4 min-w-4 items-center justify-center rounded-full bg-action px-1 text-[0.625rem] font-semibold tabular-nums text-white">
                {activeFilterCount}
              </span>
            )}
          </Button>
          {canExport && <DownloadMenu label="Export" onPick={exportHistory} />}
        </div>
      </div>

      {stepUp.modal}
      {actionError && (
        <div role="alert" className="rounded-lg border border-danger/30 bg-danger/10 px-4 py-2.5 text-sm text-danger">
          {actionError}
        </div>
      )}

      {filterOpen && (
        <div className="flex flex-wrap items-center gap-3 rounded-lg border border-line bg-surface-subtle px-3.5 py-2.5 text-sm">
          <div className="flex items-center gap-2 text-ink-soft">
            <span>Year</span>
            <Select
              aria-label="Academic year"
              value={activeYearFilter}
              onChange={(v) => {
                setYearFilter(v)
                setPage(1)
              }}
              className="!h-8 min-w-32 text-xs"
            >
              <option value="all">All years</option>
              {years.map((y) => (
                <option key={y} value={y}>{y}</option>
              ))}
            </Select>
          </div>
          <div className="flex items-center gap-2 text-ink-soft">
            <span>Term</span>
            <Select
              aria-label="Academic term"
              value={activeTermFilter}
              onChange={(v) => {
                setTermFilter(v)
                setPage(1)
              }}
              className="!h-8 min-w-32 text-xs"
            >
              <option value="all">All terms</option>
              {terms.map((t) => (
                <option key={t} value={t}>{t}</option>
              ))}
            </Select>
          </div>
          {activeFilterCount > 0 && (
            <Button
              variant="link"
              onClick={() => {
                setYearFilter('all')
                setTermFilter('all')
                setPage(1)
              }}
            >
              Clear filters
            </Button>
          )}
        </div>
      )}

      <Table
        columns={columns}
        rows={visible}
        {...sorting.tableProps}
        rowKey={(r) => r.id}
        rowMenu={canViewEducation || canEdit || canRecord ? actionsFor : undefined}
        onRowClick={canViewEducation ? (r) => navigate(`/education/${encodeURIComponent(r.id)}${beneficiaryQuery}`, { state: navState }) : undefined}
        emptyMessage="No academic records found."
      />

      <Pagination
        page={safePage}
        pageSize={pageSize}
        totalItems={filteredRecords.length}
        itemLabel="records"
        onPageChange={setPage}
        onPageSizeChange={(s) => {
          setPageSize(s)
          setPage(1)
        }}
      />

      <div className="flex items-start gap-2.5 rounded-lg bg-action/5 px-4 py-3.5 text-sm text-ink-soft">
        <Info className="mt-0.5 size-4 shrink-0 text-action" />
        <p>
          <span className="font-medium text-ink">Average Grade</span> is calculated based on available subject
          grades.
          <br />
          <span className="font-medium text-ink">Grade Scale:</span>{' '}
          {gradeScale.map((g, i) => (
            <span key={g.grade}>
              {g.grade} ({g.range}){i < gradeScale.length - 1 && ' • '}
            </span>
          ))}
        </p>
      </div>

      <ImportDataModal
        open={importOpen}
        onClose={() => setImportOpen(false)}
        onImport={({ target, file }) => {
          setImportOpen(false)
          if (!canEdit) return
          if (target === 'records') {
            const currentRecord = records.find((r) => r.isCurrent) ?? records[0]
            try {
              addAcademicRecord(
                {
                  id: makeEducationId('ar'),
                  beneficiaryId,
                  academicYear: currentRecord?.academicYear ?? '2026',
                  level: currentRecord?.level ?? 'Form 2',
                  term: 'Term 2',
                  recordDate: formatDate(localTodayIso()),
                  recordedBy: user.name,
                  subjectsRecorded: 0,
                  averageGrade: '—',
                  gradeLabel: 'Pending',
                  gradePoints: 0,
                  position: 0,
                  totalInClass: currentRecord?.totalInClass ?? 0,
                  notes: `Imported from ${file.name}. Review and complete the details.`,
                },
                beneficiaryId,
              )
              setActionError(null)
              invalidateEducationQueries()
            } catch (err) {
              setActionError(err instanceof UserFacingError ? err.message : 'Unable to import academic record.')
            }
          } else {
            const currentRecord = records.find((r) => r.isCurrent) ?? records[0]
            if (currentRecord && canViewEducation) {
              navigate(`/education/${encodeURIComponent(currentRecord.id)}${beneficiaryQuery}`, { state: { tab: 'subjects', beneficiaryId } })
            }
          }
        }}
      />

      <ReasonModal
        record={isServerApiMode && deleteTarget ? { id: deleteTarget.id, name: beneficiaryName, term: deleteTarget } : null}
        onClose={() => setDeleteTarget(null)}
        onConfirm={({ term }, reason) => remove(term, reason)}
        busy={saving}
        refusal={actionError}
        fieldId="withdraw-record"
        title="Withdraw academic record"
        confirmLabel="Withdraw"
        placeholder="Why this record should not count"
        explain={({ term }) => `${term.term} ${term.academicYear} leaves ${beneficiaryName}'s academic history. What was recorded and your reason are kept.`}
      />

      <DeleteRecordModal
        record={isServerApiMode ? null : deleteTarget}
        beneficiaryName={beneficiaryName}
        onClose={() => setDeleteTarget(null)}
        onDelete={() => {
          if (deleteTarget) void remove(deleteTarget, '')
          setDeleteTarget(null)
        }}
      />
    </div>
  )
}
