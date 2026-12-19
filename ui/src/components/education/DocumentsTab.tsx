import { FileText, Plus, MoreVertical, Eye, Download, Trash2 } from 'lucide-react'
import { Table, type Column } from '@/components/ui/Table'
import { Menu } from '@/components/ui/Menu'
import type { EducationDocument } from '@/lib/educationTypes'

interface Props {
  documents: EducationDocument[]
  onUpload: () => void
  onView: (doc: EducationDocument) => void
  onDelete: (doc: EducationDocument) => void
}

export function DocumentsTab({ documents, onUpload, onView, onDelete }: Props) {
  const columns: Column<EducationDocument>[] = [
    {
      header: 'Document',
      accessor: (d) => (
        <span className="flex items-center gap-2.5">
          <span className="flex size-8 shrink-0 items-center justify-center rounded-md bg-brand-red/10 text-brand-red">
            <FileText className="size-4" />
          </span>
          <span className="font-medium text-ink">{d.name}</span>
        </span>
      ),
    },
    { header: 'Category', accessor: (d) => d.category },
    { header: 'Uploaded By', accessor: (d) => d.uploadedBy },
    { header: 'Date', accessor: (d) => d.date },
    { header: 'Size', accessor: (d) => d.size },
    {
      header: '',
      align: 'right',
      accessor: (d) => (
        <Menu
          trigger={
            <button className="rounded-md p-1.5 text-ink-soft hover:bg-surface-muted" aria-label="Document actions">
              <MoreVertical className="size-4" />
            </button>
          }
          items={[
            { label: 'View Document', icon: Eye, onClick: () => onView(d) },
            { label: 'Download', icon: Download, onClick: () => onView(d) },
            { label: 'Delete Document', icon: Trash2, onClick: () => onDelete(d), variant: 'danger', divider: true },
          ]}
        />
      ),
    },
  ]

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <p className="text-sm text-ink-soft">Termly reports, certificates, and other education documents for this student.</p>
        <button
          onClick={onUpload}
          className="flex items-center gap-1.5 rounded-lg bg-action px-3.5 py-2 text-sm font-medium text-white hover:bg-action-hover"
        >
          <Plus className="size-4" /> Upload Document
        </button>
      </div>

      <Table columns={columns} rows={documents} rowKey={(d) => d.id} emptyMessage="No documents uploaded yet." />

      <p className="text-sm text-ink-soft">
        Showing <span className="font-medium text-ink">1</span> to{' '}
        <span className="font-medium text-ink">{documents.length}</span> of{' '}
        <span className="font-medium text-ink">{documents.length}</span> documents
      </p>
    </div>
  )
}
