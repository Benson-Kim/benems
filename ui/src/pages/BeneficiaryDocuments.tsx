import { useState } from 'react'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import {
  Eye,
  Download,
  Pencil,
  Repeat,
  FolderInput,
  Trash2,
  MoreVertical,
  Home,
  BookOpen,
  CalendarDays,
  Archive,
  RefreshCw,
  ArrowLeftRight,
  TrendingUp,
  Phone,
  MapPin,
  LifeBuoy,
  UserCheck,
  Upload,
  MessageSquare,
  Mail,
  GitMerge,
  ChevronRight,
} from 'lucide-react'
import { TabPanel, Tabs } from '@/components/ui/Tabs'
import { Table, type Column } from '@/components/ui/Table'
import { Pagination } from '@/components/ui/Pagination'
import { useTableSort } from '@/components/ui/useTableSort'
import { Menu, type MenuItem, type MenuSection } from '@/components/ui/Menu'
import { documentDownloadItem, documentDownloadItems } from '@/components/ui/downloadItems'
import { BeneficiaryHeader } from '@/components/beneficiary/BeneficiaryHeader'
import { BeneficiaryNotFound } from '@/components/beneficiary/BeneficiaryNotFound'
import { ChangeStatusPanel } from '@/components/beneficiary/ChangeStatusPanel'
import { CreateSupportCaseModal } from '@/components/beneficiary/CreateSupportCaseModal'
import { AssignOwnerModal, type StaffOption } from '@/components/beneficiary/AssignOwnerModal'
import { DocumentsHeader } from '@/components/documents/DocumentsHeader'
import { defaultDocumentFilters, type DocumentFilters } from '@/lib/documentFilters'
import { UploadDocumentModal } from '@/components/documents/UploadDocumentModal'
import { ReplaceDocumentModal } from '@/components/documents/ReplaceDocumentModal'
import { MoveDocumentModal } from '@/components/documents/MoveDocumentModal'
import { DeleteDocumentModal } from '@/components/documents/DeleteDocumentModal'
import { FamilyTab } from './FamilyTab'
import { EducationTab } from './EducationTab'
import { EngagementTab } from './EngagementTab'
import { OverviewTab } from './OverviewTab'
import { TimelineTab } from './TimelineTab'
import { BeneficiaryForm } from '@/components/beneficiary/BeneficiaryForm'
import { ArchiveRecordModal, DeleteRecordModal } from '@/components/ui/RecordActions'
import { ActionNotice } from '@/components/ui/ActionNotice'
import { useRecordAction } from '@/components/ui/useRecordAction'
import { deleteBeneficiary } from '@/lib/beneficiaryActions'
import {
  archiveBeneficiary,
  fetchBeneficiary,
  restoreBeneficiary,
  updateBeneficiary,
  type BeneficiarySummary,
} from '@/lib/beneficiaryList'
import type { BeneficiaryStatus } from '@/lib/beneficiaryStatus'
import type { Doc } from '@/lib/types'
import { Button, IconButton } from '@/components/ui/Button'
import { dayTimestamp, sizeInBytes } from '@/lib/sort'

const docs: Doc[] = [
  { id: '1', name: 'Admission Letter', category: 'Admission', uploadedBy: 'Grace Wanjiku', date: '15 Jan 2023', size: '245 KB' },
  { id: '2', name: 'Birth Certificate', category: 'Identity', uploadedBy: 'Grace Wanjiku', date: '22 Apr 2023', size: '512 KB' },
  { id: '3', name: 'Term 1 Report 2025', category: 'Academic', uploadedBy: 'Grace Wanjiku', date: '12 Apr 2025', size: '1.2 MB' },
  { id: '4', name: 'Student Photo', category: 'Identity', uploadedBy: 'Grace Wanjiku', date: '10 Jan 2024', size: '320 KB' },
  { id: '5', name: 'ID/Student Card', category: 'Identity', uploadedBy: 'Grace Wanjiku', date: '10 Jan 2024', size: '180 KB' },
  { id: '6', name: 'KCPE Result Slip', category: 'Academic', uploadedBy: 'Grace Wanjiku', date: '05 Jan 2023', size: '421 KB' },
  { id: '7', name: 'Medical Report', category: 'Health', uploadedBy: 'Peter Kamau', date: '18 Feb 2024', size: '298 KB' },
  { id: '8', name: 'Guardian Consent Form', category: 'Other', uploadedBy: 'Grace Wanjiku', date: '15 Jan 2023', size: '96 KB' },
]

const defaultTab = 'overview'

const tabs = [
  { value: 'overview', label: 'Overview' },
  { value: 'education', label: 'Education' },
  { value: 'family', label: 'Family' },
  { value: 'engagement', label: 'Engagement' },
  { value: 'documents', label: 'Documents' },
  { value: 'timeline', label: 'Timeline' },
]

export function BeneficiaryDocuments() {
  const { beneficiaryId = '' } = useParams()
  const { data: beneficiary, isPending, isError } = useQuery({
    queryKey: ['beneficiary', beneficiaryId],
    queryFn: () => fetchBeneficiary(beneficiaryId),
  })

  if (isPending) return <p className="text-sm text-ink-soft">Loading profile…</p>
  if (isError) return <p className="text-sm text-danger">This profile could not be loaded. Try again shortly.</p>
  if (!beneficiary) return <BeneficiaryNotFound id={beneficiaryId} />

  return (
    <div className="animate-content-in">
      <BeneficiaryProfile key={beneficiary.id} beneficiary={beneficiary} />
    </div>
  )
}

function BeneficiaryProfile({ beneficiary }: Readonly<{ beneficiary: BeneficiarySummary }>) {
  const navigate = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()
  const [tab, setTab] = useState(() => {
    const requested = searchParams.get('tab') ?? defaultTab
    return tabs.some((t) => t.value === requested) ? requested : defaultTab
  })
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(10)

  const [items, setItems] = useState(docs)
  const [filters, setFilters] = useState<DocumentFilters>(defaultDocumentFilters)
  const [uploadOpen, setUploadOpen] = useState(false)
  const [replaceDoc, setReplaceDoc] = useState<Doc | null>(null)
  const [moveDoc, setMoveDoc] = useState<Doc | null>(null)
  const [deleteDoc, setDeleteDoc] = useState<Doc | null>(null)

  const { notice, setNotice, act } = useRecordAction(
    'This record changed since the page loaded. The page is now up to date, so try again.',
  )
  const [editing, setEditing] = useState(false)
  const [deleting, setDeleting] = useState<BeneficiarySummary | null>(null)
  const [archiving, setArchiving] = useState<BeneficiarySummary | null>(null)
  const change = (changes: Parameters<typeof updateBeneficiary>[2], done: string) =>
    act(() => updateBeneficiary(beneficiary.id, beneficiary.version, changes), done)
  const [caseBadge, setCaseBadge] = useState<string | undefined>(undefined)
  const [statusPanelOpen, setStatusPanelOpen] = useState(false)
  const [supportCaseOpen, setSupportCaseOpen] = useState(false)
  const [assignOwnerOpen, setAssignOwnerOpen] = useState(false)

  const openTab = (value: string) => {
    setTab(value)
    setSearchParams(value === defaultTab ? {} : { tab: value })
  }

  const filtered = items.filter((d) => {
    if (filters.search.trim() && !d.name.toLowerCase().includes(filters.search.trim().toLowerCase())) return false
    if (filters.category !== 'All Categories' && d.category !== filters.category) return false
    if (filters.uploadedBy !== 'All Users' && d.uploadedBy !== filters.uploadedBy) return false
    return true
  })

  const actionsFor = (d: Doc): MenuItem[] => [
    { label: 'View Document', icon: Eye, onClick: () => {} },
    documentDownloadItem(d),
    { label: 'Rename', icon: Pencil, onClick: () => {} },
    { label: 'Replace Document', icon: Repeat, onClick: () => setReplaceDoc(d) },
    { label: 'Move to Another Category', icon: FolderInput, onClick: () => setMoveDoc(d) },
    { label: 'Delete Document', icon: Trash2, onClick: () => setDeleteDoc(d), variant: 'danger', divider: true },
  ]

  const columns: Column<Doc>[] = [
    {
      header: 'Document Name',
      sortValue: (d) => d.name,
      accessor: (d) => (
        <span className="flex items-center gap-2 font-medium">
          <span className="flex size-7 shrink-0 items-center justify-center rounded bg-brand-red/10 text-[10px] font-bold text-brand-red">
            PDF
          </span>
          {d.name}
        </span>
      ),
    },
    { header: 'Category', accessor: (d) => d.category, sortValue: (d) => d.category },
    { header: 'Uploaded By', accessor: (d) => d.uploadedBy, sortValue: (d) => d.uploadedBy },
    { header: 'Upload Date', accessor: (d) => d.date, sortValue: (d) => dayTimestamp(d.date) },
    { header: 'File Size', accessor: (d) => d.size, sortValue: (d) => sizeInBytes(d.size) },
    {
      header: 'Actions',
      align: 'right',
      accessor: (d) => (
        <div className="flex justify-end gap-1">
          <IconButton aria-label="View document">
            <Eye className="size-4" />
          </IconButton>
          <Menu
            width="min-w-44"
            trigger={
              <IconButton aria-label="Download">
                <Download className="size-4" />
              </IconButton>
            }
            sections={[{ label: 'Download', items: documentDownloadItems(d) }]}
          />
          <Menu
            trigger={
              <IconButton aria-label="More actions">
                <MoreVertical className="size-4" />
              </IconButton>
            }
            items={actionsFor(d)}
          />
        </div>
      ),
    },
  ]
  const sorting = useTableSort(columns, () => setPage(1))
  const start = (page - 1) * pageSize
  const visible = sorting.apply(filtered).slice(start, start + pageSize)

  const moreSections: MenuSection[] = [
    {
      label: 'Student Management',
      items: [
        { label: 'Change Status', icon: RefreshCw, endIcon: ChevronRight, onClick: () => setStatusPanelOpen(true) },
        { label: 'Transfer School', icon: ArrowLeftRight, onClick: () => {} },
        { label: 'Promote to Next Form', icon: TrendingUp, onClick: () => {} },
      ],
    },
    {
      label: 'Follow-up & Support',
      items: [
        { label: 'Log Phone Call', icon: Phone, onClick: () => {} },
        { label: 'Log School Visit', icon: MapPin, onClick: () => {} },
        { label: 'Create Support Case', icon: LifeBuoy, onClick: () => setSupportCaseOpen(true) },
        { label: 'Assign Owner', icon: UserCheck, onClick: () => setAssignOwnerOpen(true) },
      ],
    },
    {
      label: 'Documents',
      items: [{ label: 'Upload Document', icon: Upload, onClick: () => setUploadOpen(true) }],
    },
    {
      label: 'Communication',
      items: [
        { label: 'Send SMS', icon: MessageSquare, onClick: () => {} },
        { label: 'Send Email', icon: Mail, onClick: () => {} },
      ],
    },
    {
      label: 'Advanced',
      items: [
        { label: 'Merge Duplicate Record', icon: GitMerge, onClick: () => {} },
        {
          label: 'Archive Record',
          icon: Archive,
          onClick: () => setArchiving(beneficiary),
          variant: 'danger',
        },
      ],
    },
  ]

  const panel = () => {
    switch (tab) {
      case 'documents':
        return (
          <div className="space-y-4 rounded-xl border border-line bg-surface p-5">
            <DocumentsHeader filters={filters} onApplyFilters={setFilters} onUpload={() => setUploadOpen(true)} />
            <Table
              columns={columns}
              rows={visible}
              {...sorting.tableProps}
              rowKey={(d) => d.id}
              rowMenu={actionsFor}
              emptyMessage="No documents match your filters."
            />
            <Pagination
              page={page}
              pageSize={pageSize}
              totalItems={filtered.length}
              onPageChange={setPage}
              onPageSizeChange={(s) => {
                setPageSize(s)
                setPage(1)
              }}
            />
          </div>
        )
      case 'family':
        return <FamilyTab beneficiaryName={beneficiary.name} />
      case 'education':
        return <EducationTab beneficiaryName={beneficiary.name} />
      case 'engagement':
        return <EngagementTab beneficiary={beneficiary} />
      case 'timeline':
        return <TimelineTab beneficiary={beneficiary} />
      default:
        return <OverviewTab beneficiary={beneficiary} onOpenTab={openTab} />
    }
  }

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <BeneficiaryHeader
        name={beneficiary.name}
        initials={beneficiary.initials}
        status={beneficiary.status}
        typeBadge={beneficiary.stage}
        id={beneficiary.id}
        back={{ label: 'Back to Beneficiaries', to: '/beneficiaries' }}
        onAddNote={() => void navigate('/family/note')}
        ownerName={beneficiary.caseOwner}
        onEdit={() => setEditing(true)}
        showActions={!beneficiary.archivedAt}
        caseBadge={caseBadge}
        info={[
          { icon: Home, label: 'School', value: beneficiary.school },
          { icon: BookOpen, label: 'Level', value: beneficiary.level },
          { icon: MapPin, label: 'County', value: beneficiary.county },
          { icon: CalendarDays, label: 'Last Contact', value: beneficiary.lastContact },
        ]}
        moreSections={moreSections}
        stamp={beneficiary}
      />

      {beneficiary.archivedAt && (
        <div className="flex flex-col gap-3 rounded-xl border border-warning/30 bg-warning/10 p-4 sm:flex-row sm:items-center sm:justify-between">
          <p className="text-sm text-ink">
            This record is archived, so it is hidden from the current list and cannot be changed. Restore it to work on it
            again.{beneficiary.archiveReason && ` Reason: ${beneficiary.archiveReason}`}
          </p>
          <div className="flex shrink-0 gap-2">
            <Button
              onClick={() =>
                void act(
                  () => restoreBeneficiary(beneficiary.id, beneficiary.version),
                  `${beneficiary.name} is restored to the current list.`,
                )
              }
            >
              Restore
            </Button>
            <Button variant="danger" onClick={() => setDeleting(beneficiary)}>
              Delete for good
            </Button>
          </div>
        </div>
      )}
      <ActionNotice notice={notice} />

      <Tabs id="profile" items={tabs} value={tab} onChange={openTab} />

      <TabPanel id="profile" items={tabs} value={tab}>
        {panel()}
      </TabPanel>

      <ChangeStatusPanel
        open={statusPanelOpen}
        beneficiaryName={beneficiary.name}
        currentStatus={beneficiary.status}
        onClose={() => setStatusPanelOpen(false)}
        onUpdate={(newStatus) => {
          setStatusPanelOpen(false)
          void change({ status: newStatus as BeneficiaryStatus }, `Status is now ${newStatus}.`)
        }}
      />

      <CreateSupportCaseModal
        open={supportCaseOpen}
        onClose={() => setSupportCaseOpen(false)}
        onCreate={(type) => {
          setCaseBadge(type)
          setSupportCaseOpen(false)
        }}
      />

      <AssignOwnerModal
        open={assignOwnerOpen}
        currentOwner={beneficiary.caseOwner}
        onClose={() => setAssignOwnerOpen(false)}
        onAssign={(staff: StaffOption) => {
          setAssignOwnerOpen(false)
          void change({ caseOwner: staff.name }, `${staff.name} now owns this case.`)
        }}
      />

      {editing && (
        <BeneficiaryForm
          beneficiary={beneficiary}
          onClose={() => setEditing(false)}
          onSaved={(saved) => {
            setEditing(false)
            setNotice({ tone: 'status', text: `${saved.name} is saved.` })
          }}
        />
      )}

      <ArchiveRecordModal
        record={archiving}
        onClose={() => setArchiving(null)}
        onConfirm={(b, reason) =>
          void act(
            () => archiveBeneficiary(b.id, b.version, reason),
            `${b.name} is archived.`,
            { run: (r) => restoreBeneficiary(r.id, r.version), done: `${b.name} is restored. You can change the record again.` },
          )
        }
      />

      <DeleteRecordModal
        record={deleting}
        onClose={() => setDeleting(null)}
        onConfirm={async (b) => {
          const done = `${b.name} is deleted.`
          if (await act(() => deleteBeneficiary(b.id, b.version), done))
            void navigate('/beneficiaries?view=archived', { state: { notice: { tone: 'status', text: done } } })
        }}
      />

      <UploadDocumentModal
        open={uploadOpen}
        onClose={() => setUploadOpen(false)}
        onComplete={({ category, file, fields }) => {
          setItems((prev) => [
            {
              id: `${Date.now()}`,
              name: fields.documentType || file.name,
              category,
              uploadedBy: 'Grace Wanjiku',
              date: new Date().toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' }),
              size: `${Math.max(1, Math.round(file.size / 1024))} KB`,
            },
            ...prev,
          ])
          setUploadOpen(false)
        }}
      />

      <ReplaceDocumentModal
        doc={replaceDoc}
        onClose={() => setReplaceDoc(null)}
        onReplace={() => setReplaceDoc(null)}
      />

      <MoveDocumentModal
        doc={moveDoc}
        onClose={() => setMoveDoc(null)}
        onMove={(category) => {
          setItems((prev) => prev.map((d) => (d.id === moveDoc?.id ? { ...d, category } : d)))
          setMoveDoc(null)
        }}
      />

      <DeleteDocumentModal
        doc={deleteDoc}
        beneficiaryName={beneficiary.name}
        onClose={() => setDeleteDoc(null)}
        onDelete={() => {
          setItems((prev) => prev.filter((d) => d.id !== deleteDoc?.id))
          setDeleteDoc(null)
        }}
      />
    </div>
  )
}
