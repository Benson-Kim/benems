import { useRef, useState } from 'react'
import { UploadCloud } from 'lucide-react'
import { Modal, ModalButton } from '@/components/ui/Modal'
import { DocumentSummaryCard } from './DocumentSummaryCard'
import type { Doc } from '@/lib/types'

interface ReplaceDocumentModalProps {
  doc: Doc | null
  onClose: () => void
  onReplace: (file: File | null, notes: string) => void
}

const NOTES_LIMIT = 200

export function ReplaceDocumentModal({ doc, onClose, onReplace }: ReplaceDocumentModalProps) {
  const [file, setFile] = useState<File | null>(null)
  const [notes, setNotes] = useState('')
  const inputRef = useRef<HTMLInputElement>(null)

  if (!doc) return null

  const handleClose = () => {
    setFile(null)
    setNotes('')
    onClose()
  }

  return (
    <Modal
      open={!!doc}
      onClose={handleClose}
      title="Replace Document"
      footer={
        <>
          <ModalButton variant="secondary" onClick={handleClose}>Cancel</ModalButton>
          <ModalButton variant="primary" onClick={() => onReplace(file, notes)}>Replace Document</ModalButton>
        </>
      }
    >
      <div className="space-y-5">
        <p className="text-sm text-ink-soft">
          Upload a new file to replace the existing document. The current file will be replaced with the new one.
        </p>

        <div className="space-y-1.5">
          <p className="text-sm font-medium text-ink">Document to Replace</p>
          <DocumentSummaryCard name={doc.name} meta={`Uploaded on ${doc.date} · ${doc.size}`} />
        </div>

        <div className="space-y-1.5">
          <label className="text-sm font-medium text-ink">
            Upload New Document <span className="text-brand-red">*</span>
          </label>
          <div
            onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => {
              e.preventDefault()
              if (e.dataTransfer.files[0]) setFile(e.dataTransfer.files[0])
            }}
            className="flex flex-col items-center gap-2 rounded-lg border-2 border-dashed border-line bg-surface-muted px-6 py-8 text-center"
          >
            <UploadCloud className="size-6 text-action" />
            <p className="text-sm text-ink">
              {file ? (
                <span className="font-medium text-ink">{file.name}</span>
              ) : (
                <>
                  Drag and drop file here or{' '}
                  <button
                    type="button"
                    onClick={() => inputRef.current?.click()}
                    className="rounded-md border border-line bg-surface px-2.5 py-1 text-sm font-medium text-ink hover:bg-surface-muted"
                  >
                    Choose File
                  </button>
                </>
              )}
            </p>
            <p className="text-xs text-ink-soft">Accepted formats: PDF, JPG, PNG &nbsp;|&nbsp; Maximum file size: 10MB</p>
            <input
              ref={inputRef}
              type="file"
              accept=".pdf,.jpg,.jpeg,.png"
              className="hidden"
              onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            />
          </div>
        </div>

        <div className="space-y-1.5">
          <label className="text-sm font-medium text-ink">Additional Notes (Optional)</label>
          <div className="relative">
            <textarea
              value={notes}
              maxLength={NOTES_LIMIT}
              onChange={(e) => setNotes(e.target.value)}
              placeholder="Add any notes about this replacement..."
              rows={3}
              className="w-full resize-none rounded-lg border border-line bg-surface px-3.5 py-2.5 pb-6 text-sm text-ink placeholder:text-ink-soft focus:border-action focus:outline-none"
            />
            <span className="pointer-events-none absolute bottom-2 right-3 text-xs text-ink-soft">
              {notes.length}/{NOTES_LIMIT}
            </span>
          </div>
        </div>
      </div>
    </Modal>
  )
}
