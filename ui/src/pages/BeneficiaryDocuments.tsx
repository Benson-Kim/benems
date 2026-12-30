import { useEffect, useId, useMemo, useRef, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { can } from '@/lib/permissions'
import { formatDate, isoOfDisplay, localTodayIso, partsOfIso } from '@/lib/dates'
import { isServerApiMode } from '@/lib/apiMode'
import { beneficiaryQueryKeys } from '@/features/beneficiaries/beneficiaryQueryKeys'
import { requestServerMerge } from '@/features/beneficiaries/serverBeneficiaries'
import { errorText } from '@/lib/errors'
import { useKeyedIdempotency } from '@/lib/idempotency'
import { invalidateEach } from '@/lib/invalidateEach'
import { useSignedInUser } from '@/lib/session'
import {
  ArrowLeft,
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
import { useStepUpGate } from '@/components/auth/useStepUpGate'
import { BeneficiaryRecords } from '@/components/beneficiary/BeneficiaryRecords'
import { BeneficiaryHeader } from '@/components/beneficiary/BeneficiaryHeader'
import { BeneficiaryNotFound } from '@/components/beneficiary/BeneficiaryNotFound'
import { ChangeStatusPanel } from '@/components/beneficiary/ChangeStatusPanel'
import { CreateSupportCaseModal } from '@/components/beneficiary/CreateSupportCaseModal'
import { AssignOwnerModal, type StaffOption } from '@/components/beneficiary/AssignOwnerModal'
import {
  LogContactModal,
  MergeDuplicateModal,
  PromoteLevelModal,
  RenameDocumentModal,
  SendMessageModal,
  TransferSchoolModal,
  ViewDocumentPanel,
  type ContactKind,
  type MessageChannel,
} from '@/components/beneficiary/BeneficiaryActionModals'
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
  beneficiaryCode,
  fetchBeneficiary,
  restoreBeneficiary,
  schoolAuthContext,
  updateBeneficiary,
  type BeneficiarySummary,
  isLaterContact,
  lastContactDay,
} from '@/lib/beneficiaryList'
import {
  addBeneficiaryDocument,
  addContactLog,
  addProfileActivity,
  addMergeRequest,
  addQueuedMessage,
  createSupportCase,
  deleteBeneficiaryDocument,
  getActiveSupportCase,
  keepsProfileExtras,
  listBeneficiaryDocuments,
  moveBeneficiaryDocument,
  renameBeneficiaryDocument,
  replaceBeneficiaryDocument,
} from '@/lib/beneficiaryProfileStore'
import type { BeneficiaryStatus } from '@/lib/beneficiaryStatus'
import { changeBeneficiaryStatus } from '@/lib/statusHistory'
import type { Doc } from '@/lib/types'
import { Button, IconButton } from '@/components/ui/Button'
import { dayTimestamp, sizeInBytes } from '@/lib/sort'

const defaultTab = 'overview'

const tabs = [
  { value: 'overview', label: 'Overview' },
  { value: 'education', label: 'Education' },
  { value: 'family', label: 'Family' },
  { value: 'engagement', label: 'Engagement' },
  { value: 'documents', label: 'Documents' },
  { value: 'timeline', label: 'Timeline' },
].filter((t) => keepsProfileExtras || (t.value !== 'engagement' && t.value !== 'documents'))

const documentDataColumns: Column<Doc>[] = [
  {
    header: 'Document Name',
    sortValue: (d) => d.name,
    accessor: (d) => (
      <span className="flex items-center gap-2 font-medium">
        <span className="flex size-7 shrink-0 items-center justify-center rounded bg-brand-red/10 text-[0.625rem] font-bold text-brand-red">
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
]

export function BeneficiaryDocuments() {
  const { beneficiaryId: rawBeneficiaryId = '' } = useParams()
  const beneficiaryId = rawBeneficiaryId.trim()
  const { data: beneficiary, isLoading, isError, error, isFetching, refetch } = useQuery({
    queryKey: ['beneficiary', beneficiaryId],
    queryFn: ({ signal }) => fetchBeneficiary(beneficiaryId, signal),
    enabled: Boolean(beneficiaryId),
  })

  if (isLoading) return <p className="text-sm text-ink-soft">Loading profile…</p>
  if (isError) {
    return (
      <div className="space-y-3" role="alert">
        <Link to="/beneficiaries" className="inline-flex items-center gap-1.5 text-sm font-medium text-action">
          <ArrowLeft className="size-4" /> Beneficiaries
        </Link>
        <p className="text-sm text-danger">{errorText(error, 'This profile could not be loaded. Try again shortly.')}</p>
        <Button variant="secondary" size="sm" disabled={isFetching} onClick={() => void refetch()}>
          {isFetching ? 'Retrying…' : 'Try again'}
        </Button>
      </div>
    )
  }
  if (!beneficiary) return <BeneficiaryNotFound id={beneficiaryId} />

  return (
    <div className="animate-content-in">
      <BeneficiaryProfile key={beneficiary.id} beneficiary={beneficiary} />
    </div>
  )
}

function BeneficiaryProfile({ beneficiary }: Readonly<{ beneficiary: BeneficiarySummary }>) {
  const routeMountedRef = useRef(true)
  useEffect(() => {
    routeMountedRef.current = true
    return () => {
      routeMountedRef.current = false
    }
  }, [])
  const tabsId = useId()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const user = useSignedInUser()
  const isArchived = Boolean(beneficiary.archivedAt)
  const scope = schoolAuthContext(beneficiary.school)
  const canEditBeneficiary = can(user, 'beneficiary.edit', scope)
  const canDeleteBeneficiary = !isServerApiMode && can(user, 'beneficiary.delete', scope)
  const canContact = keepsProfileExtras && can(user, 'beneficiary.contact', scope)
  const canSupportCase = keepsProfileExtras && can(user, 'beneficiary.supportCase', scope)
  const canChangeDocuments = keepsProfileExtras && canEditBeneficiary && !isArchived
  const canNote = can(user, 'beneficiary.note', scope)
  const canExport = can(user, 'export.request', { grantExpiresAt: user.grantExpiresAt })
  const stepUp = useStepUpGate('download these document details')

  const [searchParams, setSearchParams] = useSearchParams()
  const requestedTab = searchParams.get('tab')?.trim() || defaultTab
  const tab = tabs.some((t) => t.value === requestedTab) ? requestedTab : defaultTab
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(10)

  const [items, setItems] = useState<Doc[]>(() => listBeneficiaryDocuments(beneficiary.id))
  const [filters, setFilters] = useState<DocumentFilters>(defaultDocumentFilters)
  const [uploadOpen, setUploadOpen] = useState(false)
  const [replaceDoc, setReplaceDoc] = useState<Doc | null>(null)
  const [moveDoc, setMoveDoc] = useState<Doc | null>(null)
  const [deleteDoc, setDeleteDoc] = useState<Doc | null>(null)
  const [viewDoc, setViewDoc] = useState<Doc | null>(null)
  const [renameDoc, setRenameDoc] = useState<Doc | null>(null)
  const [transferOpen, setTransferOpen] = useState(false)
  const [promoteOpen, setPromoteOpen] = useState(false)
  const [contactKind, setContactKind] = useState<ContactKind | null>(null)
  const [messageChannel, setMessageChannel] = useState<MessageChannel | null>(null)
  const [mergeOpen, setMergeOpen] = useState(false)

  const { notice, setNotice, act, busy } = useRecordAction(
    'This record changed since the page loaded. The page is now up to date, so try again.',
    null,
    beneficiaryQueryKeys,
  )
  const { sendOnce } = useKeyedIdempotency()
  const refusal = notice?.tone === 'alert' ? notice.text : null
  const [editing, setEditing] = useState(false)
  const [deleting, setDeleting] = useState<BeneficiarySummary | null>(null)
  const [archiving, setArchiving] = useState<BeneficiarySummary | null>(null)
  const change = (changes: Parameters<typeof updateBeneficiary>[2], done: string) =>
    act(
      () =>
        sendOnce(['update', beneficiary.version, changes], (idempotencyKey) =>
          updateBeneficiary(beneficiary.id, beneficiary.version, changes, { opened: beneficiary, idempotencyKey }),
        ),
      done,
    )
  const restore = (b: Pick<BeneficiarySummary, 'id' | 'version'>) =>
    sendOnce(['restore', b.id, b.version], (idempotencyKey) => restoreBeneficiary(b.id, b.version, { idempotencyKey }))
  const [caseBadge, setCaseBadge] = useState<string | undefined>(
    () => getActiveSupportCase(beneficiary.id)?.caseType,
  )
  const [statusPanelOpen, setStatusPanelOpen] = useState(false)
  const [supportCaseOpen, setSupportCaseOpen] = useState(false)
  const [assignOwnerOpen, setAssignOwnerOpen] = useState(false)

  const refreshTimeline = () => void invalidateEach(queryClient, beneficiaryQueryKeys)

  const openTab = (value: string) => {
    if (!tabs.some((t) => t.value === value)) return
    const params = new URLSearchParams(searchParams)
    if (value === defaultTab) params.delete('tab')
    else params.set('tab', value)
    if (params.toString() === searchParams.toString()) return
    setSearchParams(params, { replace: true })
  }

  const uploaders = useMemo(
    () => Array.from(new Set(items.map((d) => d.uploadedBy).filter(Boolean))).sort(),
    [items],
  )

  const filtered = useMemo(() => {
    const query = filters.search.trim().toLowerCase()
    const today = filters.dateRange !== 'Any time' ? localTodayIso() : ''
    const todayMs = today ? Date.parse(today) : 0
    const dayMs = 24 * 60 * 60 * 1000
    return items.filter((d) => {
      if (query && !d.name.toLowerCase().includes(query)) return false
      if (filters.category !== 'All Categories' && d.category !== filters.category) return false
      if (filters.uploadedBy !== 'All Users' && d.uploadedBy !== filters.uploadedBy) return false
      if (filters.dateRange !== 'Any time') {
        const iso = isoOfDisplay(d.date)
        if (!iso) return false
        const diffDays = Math.floor((todayMs - Date.parse(iso)) / dayMs)
        if (filters.dateRange === 'Today' && iso !== today) return false
        if (filters.dateRange === 'Last 7 days' && (diffDays < 0 || diffDays > 7)) return false
        if (filters.dateRange === 'Last 30 days' && (diffDays < 0 || diffDays > 30)) return false
        if (filters.dateRange === 'This term' && (diffDays < 0 || diffDays > 120)) return false
        if (filters.dateRange === 'Custom range') {
          if (filters.fromDate && iso < filters.fromDate) return false
          if (filters.toDate && iso > filters.toDate) return false
        }
      }
      return true
    })
  }, [items, filters])

  const actionsFor = (d: Doc): MenuItem[] => [
    { label: 'View Document', icon: Eye, onClick: () => setViewDoc(d) },
    ...(canExport ? [documentDownloadItem(d, stepUp.requireStepUp)] : []),
    ...(canChangeDocuments
      ? [
          { label: 'Rename', icon: Pencil, onClick: () => setRenameDoc(d) },
          { label: 'Replace Document', icon: Repeat, onClick: () => setReplaceDoc(d) },
          { label: 'Move to Another Category', icon: FolderInput, onClick: () => setMoveDoc(d) },
          { label: 'Delete Document', icon: Trash2, onClick: () => setDeleteDoc(d), variant: 'danger' as const, divider: true },
        ]
      : []),
  ]

  const columns: Column<Doc>[] = [
    ...documentDataColumns,
    {
      header: 'Actions',
      align: 'right',
      accessor: (d) => (
        <div className="flex justify-end gap-1">
          <IconButton aria-label="View document" onClick={() => setViewDoc(d)}>
            <Eye className="size-4" />
          </IconButton>
          {canExport && (
            <Menu
              width="min-w-44"
              trigger={
                <IconButton aria-label="Download">
                  <Download className="size-4" />
                </IconButton>
              }
              sections={[{ label: 'Download', items: documentDownloadItems(d, stepUp.requireStepUp) }]}
            />
          )}
          {canChangeDocuments && (
            <Menu
              trigger={
                <IconButton aria-label="More actions">
                  <MoreVertical className="size-4" />
                </IconButton>
              }
              items={actionsFor(d)}
            />
          )}
        </div>
      ),
    },
  ]
  const sorting = useTableSort(filtered, columns, () => setPage(1))
  const safePage = Math.min(Math.max(1, page), Math.max(1, Math.ceil(filtered.length / pageSize)))
  if (safePage !== page) setPage(safePage)
  const start = (safePage - 1) * pageSize
  const visible = sorting.ordered.slice(start, start + pageSize)

  const moreSections: MenuSection[] = isArchived
    ? []
    : (
        [
          {
            label: 'Student Management',
            items: canEditBeneficiary
              ? [
                  { label: 'Change Status', icon: RefreshCw, endIcon: ChevronRight, disabled: busy, onClick: () => { setNotice(null); setStatusPanelOpen(true) } },
                  // These ask for a reason that the server does not keep; there, Edit changes the school or level
                  ...(keepsProfileExtras
                    ? [
                        { label: 'Transfer School', icon: ArrowLeftRight, disabled: busy, onClick: () => setTransferOpen(true) },
                        { label: 'Promote to Next Form', icon: TrendingUp, disabled: busy, onClick: () => setPromoteOpen(true) },
                      ]
                    : []),
                ]
              : [],
          },
          {
            label: 'Follow-up & Support',
            items: [
              ...(canContact
                ? [
                    { label: 'Log Phone Call', icon: Phone, disabled: busy, onClick: () => setContactKind('call') },
                    { label: 'Log School Visit', icon: MapPin, disabled: busy, onClick: () => setContactKind('visit') },
                  ]
                : []),
              ...(canSupportCase
                ? [{ label: 'Create Support Case', icon: LifeBuoy, onClick: () => setSupportCaseOpen(true) }]
                : []),
              ...(canEditBeneficiary
                ? [{ label: 'Assign Owner', icon: UserCheck, disabled: busy, onClick: () => setAssignOwnerOpen(true) }]
                : []),
            ],
          },
          {
            label: 'Documents',
            items: canChangeDocuments
              ? [{ label: 'Upload Document', icon: Upload, onClick: () => setUploadOpen(true) }]
              : [],
          },
          {
            label: 'Communication',
            items: canContact
              ? [
                  { label: 'Send SMS', icon: MessageSquare, onClick: () => setMessageChannel('sms') },
                  { label: 'Send Email', icon: Mail, onClick: () => setMessageChannel('email') },
                ]
              : [],
          },
          {
            label: 'Advanced',
            items: canEditBeneficiary
              ? [
                  { label: 'Merge Duplicate Record', icon: GitMerge, onClick: () => { setNotice(null); setMergeOpen(true) } },
                  {
                    label: 'Archive Record',
                    icon: Archive,
                    disabled: busy,
                    onClick: () => setArchiving(beneficiary),
                    variant: 'danger' as const,
                  },
                ]
              : [],
          },
        ] as MenuSection[]
      ).filter((s) => s.items.length > 0)

  const panel = () => {
    switch (tab) {
      case 'documents':
        return (
          <div className="space-y-4 rounded-xl border border-line bg-surface p-4">
            <DocumentsHeader
              filters={filters}
              uploaders={uploaders}
              onApplyFilters={(next) => {
                setFilters(next)
                setPage(1)
              }}
              onUpload={canChangeDocuments ? () => setUploadOpen(true) : undefined}
            />
            <Table
              columns={columns}
              rows={visible}
              {...sorting.tableProps}
              rowKey={(d) => d.id}
              rowMenu={actionsFor}
              emptyMessage="No documents match your filters."
            />
            <Pagination
              page={safePage}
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
        return (
          <BeneficiaryRecords part="family" beneficiaryId={beneficiary.id}>
            <FamilyTab beneficiaryId={beneficiary.id} beneficiaryName={beneficiary.name} readOnly={isArchived} onViewAllDocuments={keepsProfileExtras ? () => openTab('documents') : undefined} />
          </BeneficiaryRecords>
        )
      case 'education':
        return (
          <BeneficiaryRecords part="education" beneficiaryId={beneficiary.id}>
            <EducationTab beneficiaryId={beneficiary.id} beneficiaryName={beneficiary.name} readOnly={isArchived} />
          </BeneficiaryRecords>
        )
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
        id={beneficiaryCode(beneficiary)}
        back={{ label: 'Back to Beneficiaries', to: '/beneficiaries' }}
        onAddNote={canNote && !isArchived ? () => void navigate(`/family/note?beneficiary=${encodeURIComponent(beneficiary.id)}`, { state: { beneficiaryId: beneficiary.id } }) : undefined}
        ownerName={beneficiary.caseOwner}
        onEdit={canEditBeneficiary && !isArchived ? () => setEditing(true) : undefined}
        showActions={!isArchived}
        caseBadge={caseBadge}
        info={[
          { icon: Home, label: 'School', value: beneficiary.school },
          { icon: BookOpen, label: 'Level', value: beneficiary.level },
          { icon: MapPin, label: 'County', value: beneficiary.county },
          { icon: CalendarDays, label: 'Last Contact', value: lastContactDay(beneficiary) },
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
          {(canEditBeneficiary || canDeleteBeneficiary) && (
            <div className="flex shrink-0 gap-2">
              {canEditBeneficiary && (
                <Button
                  disabled={busy}
                  onClick={() =>
                    void act(
                      () => restore(beneficiary),
                      `${beneficiary.name} is restored to the current list.`,
                    )
                  }
                >
                  Restore
                </Button>
              )}
              {canDeleteBeneficiary && (
                <Button variant="danger" disabled={busy} onClick={() => setDeleting(beneficiary)}>
                  Delete for good
                </Button>
              )}
            </div>
          )}
        </div>
      )}
      <ActionNotice notice={notice} />
      {stepUp.modal}

      <Tabs id={tabsId} aria-label="Beneficiary profile sections" items={tabs} value={tab} onChange={openTab} />

      <TabPanel id={tabsId} items={tabs} value={tab}>
        {panel()}
      </TabPanel>

      <ChangeStatusPanel
        open={statusPanelOpen}
        error={refusal}
        busy={busy}
        beneficiaryName={beneficiary.name}
        currentStatus={beneficiary.status}
        onClose={() => setStatusPanelOpen(false)}
        onUpdate={async (newStatus, effectiveDate, reason) => {
          if (busy) return false
          const nextStatus = newStatus as BeneficiaryStatus
          const next = { status: nextStatus, date: effectiveDate, reason }
          const ok = await act(
            () =>
              sendOnce(['status', beneficiary.version, next], (idempotencyKey) => changeBeneficiaryStatus(beneficiary, next, { idempotencyKey })),
            reason ? `Status is now ${nextStatus} (${reason}).` : `Status is now ${nextStatus}.`,
          )
          if (ok) setStatusPanelOpen(false)
          return ok
        }}
      />

      <CreateSupportCaseModal
        open={supportCaseOpen}
        onClose={() => setSupportCaseOpen(false)}
        onCreate={(type, description) => {
          createSupportCase(beneficiary.id, {
            caseType: type,
            description,
            createdBy: user.name,
          })
          setCaseBadge(type)
          setSupportCaseOpen(false)
          refreshTimeline()
          setNotice({
            tone: 'status',
            text: description.trim()
              ? `Opened ${type} support case: ${description.trim()}`
              : `Opened ${type} support case for ${beneficiary.name}.`,
          })
        }}
      />

      <AssignOwnerModal
        open={assignOwnerOpen}
        busy={busy}
        currentOwner={beneficiary.caseOwner}
        onClose={() => setAssignOwnerOpen(false)}
        onAssign={async (staff: StaffOption) => {
          if (busy) return
          setAssignOwnerOpen(false)
          const ok = await change({ caseOwner: staff.name }, `${staff.name} now owns this case.`)
          if (!ok || !keepsProfileExtras) return
          addProfileActivity(beneficiary.id, {
            date: localTodayIso(),
            title: `Case owner assigned to ${staff.name}`,
            actor: user.name,
            detail: beneficiary.caseOwner ? `Previously ${beneficiary.caseOwner}` : undefined,
          })
          refreshTimeline()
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
        busy={busy}
        onClose={() => setArchiving(null)}
        refusal={refusal}
        onConfirm={(b, reason) =>
          act(
            () =>
              sendOnce(['archive', b.id, b.version, reason], (idempotencyKey) =>
                archiveBeneficiary(b.id, b.version, reason, { idempotencyKey }),
              ),
            `${b.name} is archived.`,
            { run: restore, done: `${b.name} is restored. You can change the record again.` },
          )
        }
      />

      <DeleteRecordModal
        record={deleting}
        busy={busy}
        onClose={() => setDeleting(null)}
        onConfirm={async (b) => {
          const done = `${b.name} is deleted.`
          if ((await act(() => deleteBeneficiary(b.id, b.version), done)) && routeMountedRef.current)
            void navigate('/beneficiaries?view=archived', { replace: true, state: { notice: { tone: 'status', text: done } } })
        }}
      />

      <UploadDocumentModal
        open={uploadOpen}
        onClose={() => setUploadOpen(false)}
        onComplete={({ category, file, fields }) => {
          if (isArchived) return
          const next = addBeneficiaryDocument(beneficiary.id, {
            name: fields.documentType || file.name,
            category,
            uploadedBy: user.name,
            date: formatDate(localTodayIso()),
            size: `${Math.max(1, Math.round(file.size / 1024))} KB`,
          })
          setItems(next)
          setUploadOpen(false)
          refreshTimeline()
          setNotice({ tone: 'status', text: `Uploaded "${fields.documentType || file.name}".` })
        }}
      />

      <ReplaceDocumentModal
        doc={replaceDoc}
        onClose={() => setReplaceDoc(null)}
        onReplace={(file, notes) => {
          if (replaceDoc && file) {
            const next = replaceBeneficiaryDocument(beneficiary.id, replaceDoc.id, {
              size: `${Math.max(1, Math.round(file.size / 1024))} KB`,
              date: formatDate(localTodayIso()),
              uploadedBy: user.name,
            })
            setItems(next)
            addProfileActivity(beneficiary.id, {
              date: localTodayIso(),
              title: `Replaced document "${replaceDoc.name}"`,
              actor: user.name,
              detail: notes.trim() ? `${file.name} — ${notes.trim()}` : file.name,
            })
            refreshTimeline()
            setNotice({
              tone: 'status',
              text: notes.trim()
                ? `Replaced "${replaceDoc.name}" with ${file.name} (${notes.trim()}).`
                : `Replaced "${replaceDoc.name}" with ${file.name}.`,
            })
          }
          setReplaceDoc(null)
        }}
      />

      <MoveDocumentModal
        doc={moveDoc}
        onClose={() => setMoveDoc(null)}
        onMove={(category) => {
          if (moveDoc && !isArchived) {
            setItems(moveBeneficiaryDocument(beneficiary.id, moveDoc.id, category))
            refreshTimeline()
            setNotice({ tone: 'status', text: `Moved "${moveDoc.name}" to ${category}.` })
          }
          setMoveDoc(null)
        }}
      />

      <DeleteDocumentModal
        doc={deleteDoc}
        beneficiaryName={beneficiary.name}
        onClose={() => setDeleteDoc(null)}
        onDelete={() => {
          if (deleteDoc && !isArchived) {
            setItems(deleteBeneficiaryDocument(beneficiary.id, deleteDoc.id))
            refreshTimeline()
            setNotice({ tone: 'status', text: `Deleted "${deleteDoc.name}".` })
          }
          setDeleteDoc(null)
        }}
      />

      <ViewDocumentPanel doc={viewDoc} onClose={() => setViewDoc(null)} />

      <RenameDocumentModal
        doc={renameDoc}
        onClose={() => setRenameDoc(null)}
        onRename={(doc, nextName) => {
          if (isArchived) return
          setItems(renameBeneficiaryDocument(beneficiary.id, doc.id, nextName))
          setRenameDoc(null)
          refreshTimeline()
          setNotice({ tone: 'status', text: `Renamed "${doc.name}" to "${nextName}".` })
        }}
      />

      <TransferSchoolModal
        open={transferOpen}
        busy={busy}
        beneficiaryName={beneficiary.name}
        currentSchool={beneficiary.school}
        onClose={() => setTransferOpen(false)}
        onTransfer={async (school, effectiveDate, reason) => {
          if (busy) return
          setTransferOpen(false)
          const ok = await change(
            { school },
            `Transferred ${beneficiary.name} to ${school} effective ${effectiveDate} (${reason}).`,
          )
          if (!ok) return
          addProfileActivity(beneficiary.id, {
            date: effectiveDate,
            title: `Transferred school to ${school}`,
            actor: user.name,
            detail: `From ${beneficiary.school} — ${reason}`,
          })
          refreshTimeline()
        }}
      />

      <PromoteLevelModal
        open={promoteOpen}
        busy={busy}
        beneficiaryName={beneficiary.name}
        currentLevel={beneficiary.level}
        onClose={() => setPromoteOpen(false)}
        onPromote={async (level, reason) => {
          if (busy) return
          setPromoteOpen(false)
          const ok = await change({ level }, `Promoted ${beneficiary.name} to ${level} (${reason}).`)
          if (!ok) return
          addProfileActivity(beneficiary.id, {
            date: localTodayIso(),
            title: `Promoted from ${beneficiary.level} to ${level}`,
            actor: user.name,
            detail: reason,
          })
          refreshTimeline()
        }}
      />

      <LogContactModal
        kind={contactKind}
        busy={busy}
        beneficiaryName={beneficiary.name}
        onClose={() => setContactKind(null)}
        onSave={async ({ kind, date, outcome, successful, summary }) => {
          if (busy) return
          setContactKind(null)
          if (isArchived) return
          const label = kind === 'visit' ? 'School visit' : 'Phone call'
          if (successful && !isLaterContact(beneficiary, date)) {
            setNotice({
              tone: 'status',
              text: `${label} logged (${outcome}) for ${formatDate(date)}. Latest successful contact stays ${beneficiary.lastContact}.`,
            })
          } else if (successful) {
            const displayDate = partsOfIso(date) ? formatDate(date) : date
            const ok = await change({ lastContact: displayDate }, `${label} logged (${outcome}). Latest successful contact updated to ${displayDate}.`)
            if (!ok) return
          } else {
            setNotice({
              tone: 'status',
              text: `${label} attempt logged (${outcome} on ${formatDate(date)}). Latest successful contact date unchanged.`,
            })
          }
          addContactLog(beneficiary.id, {
            kind,
            date,
            outcome,
            successful,
            summary,
            recordedBy: user.name,
          })
          refreshTimeline()
        }}
      />

      <SendMessageModal
        channel={messageChannel}
        beneficiaryName={beneficiary.name}
        onClose={() => setMessageChannel(null)}
        onSend={({ channel, subject, body }) => {
          setMessageChannel(null)
          addQueuedMessage(beneficiary.id, {
            channel,
            subject,
            body,
            sentBy: user.name,
          })
          refreshTimeline()
          const detail = channel === 'email' ? `Email "${subject}"` : 'SMS'
          setNotice({ tone: 'status', text: `${detail} queued for ${beneficiary.name} and logged to Timeline.` })
        }}
      />

      <MergeDuplicateModal
        open={mergeOpen}
        beneficiaryId={beneficiaryCode(beneficiary)}
        beneficiaryName={beneficiary.name}
        busy={busy}
        refusal={refusal}
        onClose={() => setMergeOpen(false)}
        onSubmit={async (duplicateId, reason) => {
          if (isServerApiMode) {
            const sent = await act(
              () =>
                sendOnce(['merge', beneficiary.version, duplicateId, reason], (key) => requestServerMerge(beneficiary, duplicateId, reason, key)),
              `Merge of ${duplicateId} into ${beneficiaryCode(beneficiary)} is requested. Someone else decides it under Merge requests.`,
            )
            if (sent) setMergeOpen(false)
            return sent
          }
          setMergeOpen(false)
          addMergeRequest(beneficiary.id, {
            duplicateId,
            reason,
            requestedBy: user.name,
          })
          refreshTimeline()
          setNotice({
            tone: 'status',
            text: `Steward merge request recorded for ${beneficiary.id} and ${duplicateId} (${reason}).`,
          })
          return true
        }}
      />
    </div>
  )
}
