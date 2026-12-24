import { FileText, Plus, MoreVertical, Eye, Trash2 } from 'lucide-react'
import { Table, type Column } from '@/components/ui/Table'
import { Menu, type MenuItem } from '@/components/ui/Menu'
import { documentDownloadItem } from '@/components/ui/downloadItems'
import { useStepUpGate } from '@/components/auth/useStepUpGate'
import type { EducationDocument } from '@/lib/educationTypes'
import { Button, IconButton } from '@/components/ui/Button'
import { dayTimestamp, sizeInBytes } from '@/lib/sort'
import { can } from '@/lib/permissions'
import { useSignedInUser } from '@/lib/session'

interface Props {
  documents: EducationDocument[]
  onUpload?: () => void
  onView: (doc: EducationDocument) => void
  onDelete?: (doc: EducationDocument) => void
}

const documentDataColumns: Column<EducationDocument>[] = [
  {
    header: 'Document',
    sortValue: (d) => d.name,
    accessor: (d) => (
      <span className="flex items-center gap-2.5">
        <span className="flex size-8 shrink-0 items-center justify-center rounded-md bg-action/10 text-action">
          <FileText className="size-4" />
        </span>
        <span className="font-medium text-ink">{d.name}</span>
      </span>
    ),
  },
  { header: 'Category', accessor: (d) => d.category, sortValue: (d) => d.category },
  { header: 'Uploaded By', accessor: (d) => d.uploadedBy, sortValue: (d) => d.uploadedBy },
  { header: 'Date', accessor: (d) => d.date, sortValue: (d) => dayTimestamp(d.date) },
  { header: 'Size', accessor: (d) => d.size, sortValue: (d) => sizeInBytes(d.size) },
]

export function DocumentsTab({ documents, onUpload, onView, onDelete }: Readonly<Props>) {
  const stepUp = useStepUpGate('download these document details')
  const user = useSignedInUser()
  const canExport = can(user, 'export.request', { grantExpiresAt: user.grantExpiresAt })
  const actionsFor = (d: EducationDocument): MenuItem[] => {
    const items: MenuItem[] = [{ label: 'View Document', icon: Eye, onClick: () => onView(d) }]
    if (canExport) items.push(documentDownloadItem(d, stepUp.requireStepUp, () => onView(d)))
    if (onDelete) {
      items.push({ label: 'Delete Document', icon: Trash2, onClick: () => onDelete(d), variant: 'danger', divider: true })
    }
    return items
  }

  const columns: Column<EducationDocument>[] = [
    ...documentDataColumns,
    {
      header: '',
      align: 'right',
      accessor: (d) => (
        <Menu
          trigger={
            <IconButton aria-label="Document actions">
              <MoreVertical className="size-4" />
            </IconButton>
          }
          items={actionsFor(d)}
        />
      ),
    },
  ]

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <p className="text-sm text-ink-soft">Termly reports, certificates, and other education documents for this student.</p>
        {onUpload && (
          <Button type="button" onClick={onUpload} variant="primary">
            <Plus className="size-4" /> Upload Document
          </Button>
        )}
      </div>

      <Table
        columns={columns}
        rows={documents}
        rowKey={(d) => d.id}
        rowMenu={actionsFor}
        emptyMessage="No documents uploaded yet."
      />

      <p className="text-sm text-ink-soft">
        Showing <span className="font-medium text-ink">{documents.length === 0 ? 0 : 1}</span> to{' '}
        <span className="font-medium text-ink">{documents.length}</span> of{' '}
        <span className="font-medium text-ink">{documents.length}</span> documents
      </p>
      {stepUp.modal}
    </div>
  )
}
