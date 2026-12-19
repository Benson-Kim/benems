import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import {
  TrendingUp,
  Filter,
  Upload,
  MoreVertical,
  Eye,
  Pencil,
  UploadCloud,
  FileEdit,
  Trash2,
  Info,
} from 'lucide-react'
import { Table, type Column } from '@/components/ui/Table'
import { Pagination } from '@/components/ui/Pagination'
import { useTableSort } from '@/components/ui/useTableSort'
import { Menu, type MenuItem } from '@/components/ui/Menu'
import { DownloadMenu } from '@/components/ui/DownloadMenu'
import { downloadAs, fileSlug } from '@/lib/download'
import { DeleteRecordModal } from '@/components/education/DeleteRecordModal'
import { ImportDataModal } from '@/components/education/ImportDataModal'
import { academicRecords as seedRecords, gradeScale } from '@/lib/educationData'
import { named, stacked } from '@/components/programme/cells'
import type { AcademicRecord } from '@/lib/educationTypes'
import { Button, IconButton } from '@/components/ui/Button'
import { dayTimestamp } from '@/lib/sort'

export function EducationTab({ beneficiaryName }: { beneficiaryName: string }) {
  const navigate = useNavigate()
  const [records, setRecords] = useState(seedRecords)
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(10)
  const [deleteTarget, setDeleteTarget] = useState<AcademicRecord | null>(null)
  const [importOpen, setImportOpen] = useState(false)

  const actionsFor = (r: AcademicRecord): MenuItem[] => [
    { label: 'View Details', icon: Eye, onClick: () => navigate(`/education/${r.id}`) },
    { label: 'Edit Record', icon: Pencil, onClick: () => navigate(`/education/${r.id}/edit`) },
    { label: 'Upload Report Card', icon: UploadCloud, onClick: () => navigate(`/education/${r.id}/upload-report-card`) },
    { label: 'Add Observation', icon: FileEdit, onClick: () => navigate(`/education/${r.id}/observations/new`) },
    { label: 'Delete Record', icon: Trash2, onClick: () => setDeleteTarget(r), variant: 'danger', divider: true },
  ]

  const exportDoc = () => ({
    title: `Academic Performance History: ${beneficiaryName}`,
    subtitle: `${records.length} records`,
    fileBase: `academic-history-${fileSlug(beneficiaryName)}`,
    table: {
      header: ['Academic Year', 'Term', 'Level', 'Subjects Recorded', 'Average Grade', 'Grade Points', 'Position', 'Class Size', 'Recorded By', 'Record Date'],
      rows: records.map((r) => [
        r.academicYear,
        r.term,
        r.level,
        r.subjectsRecorded,
        r.averageGrade,
        r.gradePoints.toFixed(1),
        r.position,
        r.totalInClass,
        r.recordedBy,
        r.recordDate,
      ]),
    },
  })

  const columns: Column<AcademicRecord>[] = [
    { header: 'Period', accessor: (r) => named(`${r.academicYear}, ${r.term}`, r.level), sortValue: (r) => `${r.academicYear}, ${r.term}` },
    { header: 'Subjects Recorded', accessor: (r) => r.subjectsRecorded, sortValue: (r) => r.subjectsRecorded },
    { header: 'Average Grade', accessor: (r) => r.averageGrade, sortValue: (r) => r.averageGrade },
    { header: 'Grade Points', accessor: (r) => r.gradePoints.toFixed(1), sortValue: (r) => r.gradePoints },
    { header: 'Position', accessor: (r) => `${r.position} of ${r.totalInClass}`, sortValue: (r) => r.position || null },
    { header: 'Recorded', accessor: (r) => stacked(r.recordedBy, r.recordDate), sortValue: (r) => dayTimestamp(r.recordDate) },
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
  const sorting = useTableSort(columns, () => setPage(1))
  const start = (page - 1) * pageSize
  const visible = sorting.apply(records).slice(start, start + pageSize)

  return (
    <div className="space-y-4 rounded-xl border border-line bg-surface p-5">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2.5">
          <span className="flex size-9 items-center justify-center rounded-lg bg-action/10 text-action">
            <TrendingUp className="size-4" />
          </span>
          <div>
            <h2 className="text-base font-semibold text-ink">Academic Performance History</h2>
            <p className="text-sm text-ink-soft">All academic records for {beneficiaryName}.</p>
          </div>
        </div>
        <div className="flex items-center gap-3">
          <Button
            onClick={() => setImportOpen(true)}
          >
            <Upload className="size-4" /> Import Data
          </Button>
          <Button>
            <Filter className="size-4" /> Filter
          </Button>
          <DownloadMenu label="Export" onPick={(format) => downloadAs(exportDoc(), format)} />
        </div>
      </div>

      <Table
        columns={columns}
        rows={visible}
        {...sorting.tableProps}
        rowKey={(r) => r.id}
        rowMenu={actionsFor}
        onRowClick={(r) => navigate(`/education/${r.id}`)}
        emptyMessage="No academic records found."
      />

      <Pagination
        page={page}
        pageSize={pageSize}
        totalItems={records.length}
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
          if (target === 'records') {
            const currentRecord = records.find((r) => r.isCurrent) ?? records[0]
            setRecords((prev) => [
              {
                id: `ar-${Date.now()}`,
                academicYear: currentRecord?.academicYear ?? '2026',
                level: currentRecord?.level ?? 'Form 2',
                term: 'Term 2',
                recordDate: new Date().toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' }),
                recordedBy: 'Grace Wanjiku',
                subjectsRecorded: 0,
                averageGrade: '—',
                gradeLabel: 'Pending',
                gradePoints: 0,
                position: 0,
                totalInClass: currentRecord?.totalInClass ?? 0,
                notes: `Imported from ${file.name}. Review and complete the details.`,
              },
              ...prev,
            ])
          } else {
            const currentRecord = records.find((r) => r.isCurrent) ?? records[0]
            if (currentRecord) navigate(`/education/${currentRecord.id}`, { state: { tab: 'subjects' } })
          }
        }}
      />

      <DeleteRecordModal
        record={deleteTarget}
        beneficiaryName={beneficiaryName}
        onClose={() => setDeleteTarget(null)}
        onDelete={() => {
          setRecords((prev) => prev.filter((r) => r.id !== deleteTarget?.id))
          setDeleteTarget(null)
        }}
      />
    </div>
  )
}
