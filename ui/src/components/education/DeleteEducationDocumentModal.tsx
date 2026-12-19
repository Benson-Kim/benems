import { AlertTriangle, Trash2 } from 'lucide-react'
import { Modal, ModalButton } from '@/components/ui/Modal'
import type { EducationDocument } from '@/lib/educationTypes'

interface Props {
  document: EducationDocument | null
  onClose: () => void
  onDelete: () => void
}

export function DeleteEducationDocumentModal({ document, onClose, onDelete }: Props) {
  if (!document) return null

  return (
    <Modal
      open={!!document}
      onClose={onClose}
      title="Delete Document"
      size="sm"
      footer={
        <>
          <ModalButton variant="secondary" onClick={onClose}>Cancel</ModalButton>
          <ModalButton variant="danger" onClick={onDelete}>
            <span className="flex items-center gap-2">
              <Trash2 className="size-4" /> Delete Document
            </span>
          </ModalButton>
        </>
      }
    >
      <div className="space-y-4">
        <div className="flex items-start gap-2.5 rounded-lg border border-brand-red/20 bg-brand-red/5 px-4 py-3">
          <AlertTriangle className="mt-0.5 size-4 shrink-0 text-brand-red" />
          <div className="text-sm">
            <p className="font-medium text-ink">Are you sure you want to delete this document?</p>
            <p className="mt-0.5 text-ink-soft">This action cannot be undone.</p>
          </div>
        </div>

        <div className="rounded-lg border border-line p-4">
          <p className="font-semibold text-ink">{document.name}</p>
          <p className="mt-1 text-sm text-ink-soft">
            {document.category} &middot; {document.size} &middot; Uploaded {document.date}
          </p>
        </div>
      </div>
    </Modal>
  )
}
