import { AlertTriangle, Trash2 } from 'lucide-react'
import { Modal } from '@/components/ui/Modal'
import { DocumentSummaryCard } from './DocumentSummaryCard'
import type { Doc } from '@/lib/types'
import { Button } from '@/components/ui/Button'
import { useKept } from '@/components/ui/usePresence'

interface DeleteDocumentModalProps {
  doc: Doc | null
  beneficiaryName: string
  onClose: () => void
  onDelete: () => void
}

export function DeleteDocumentModal({ doc: current, beneficiaryName, onClose, onDelete }: DeleteDocumentModalProps) {
  // Kept while the dialog animates closed after the parent clears it
  const doc = useKept(current)
  if (!doc) return null

  return (
    <Modal
      open={!!current}
      onClose={onClose}
      title="Delete Document"
      size="sm"
      footer={
        <>
          <Button type="button" variant="secondary" onClick={onClose}>Cancel</Button>
          <Button type="button" variant="danger" disabled={!current} onClick={() => { if (current) onDelete() }}>
            <span className="flex items-center gap-2">
              <Trash2 className="size-4" /> Delete Document
            </span>
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <div className="flex items-start gap-2.5 rounded-lg border border-brand-red/20 bg-brand-red/5 px-4 py-3">
          <AlertTriangle className="mt-0.5 size-4 shrink-0 text-brand-red" />
          <div className="text-sm">
            <p className="font-medium text-ink">Are you sure you want to delete this document?</p>
            <p className="mt-0.5 text-ink-soft">
              This action cannot be undone. The document will be permanently removed from the system.
            </p>
          </div>
        </div>

        <DocumentSummaryCard
          name={doc.name}
          meta={`${doc.category} · Uploaded on ${doc.date} · ${doc.size}`}
          metaSecondary={`Uploaded by ${doc.uploadedBy}`}
        />

        <p className="text-sm text-ink-soft">
          This document will be deleted from <span className="font-medium text-ink">{beneficiaryName}</span>'s record.
        </p>
      </div>
    </Modal>
  )
}
