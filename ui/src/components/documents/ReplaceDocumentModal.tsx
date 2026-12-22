import { useId, useState } from 'react'
import { Modal } from '@/components/ui/Modal'
import { DocumentSummaryCard } from './DocumentSummaryCard'
import { AttachmentsDropzone } from '@/components/family/AttachmentsDropzone'
import type { Doc } from '@/lib/types'
import { Button } from '@/components/ui/Button'
import { useKept } from '@/components/ui/usePresence'
import { TextArea } from '@/components/ui/TextArea'

interface ReplaceDocumentModalProps {
  doc: Doc | null
  onClose: () => void
  onReplace: (file: File | null, notes: string) => void
}

const NOTES_LIMIT = 200

export function ReplaceDocumentModal({ doc: current, onClose, onReplace }: ReplaceDocumentModalProps) {
  // Kept while the dialog animates closed after the parent clears it
  const doc = useKept(current)
  const [file, setFile] = useState<File | null>(null)
  const notesId = useId()
  const [notes, setNotes] = useState('')

  const [prevDocId, setPrevDocId] = useState(current?.id)
  if (current?.id !== prevDocId) {
    setPrevDocId(current?.id)
    if (current) {
      setFile(null)
      setNotes('')
    }
  }

  if (!doc) return null

  return (
    <Modal
      open={!!current}
      onClose={onClose}
      title="Replace Document"
      footer={
        <>
          <Button type="button" variant="secondary" onClick={onClose}>Cancel</Button>
          <Button
            type="button"
            variant="primary"
            disabled={!current || !file}
            onClick={() => {
              if (!current || !file) return
              onReplace(file, notes.trim())
            }}
          >
            Replace Document
          </Button>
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
          <p className="text-sm font-medium text-ink">
            Upload New Document <span className="text-brand-red">*</span>
          </p>
          <AttachmentsDropzone file={file} onFileSelect={setFile} />
        </div>

        <div className="space-y-1.5">
          <label htmlFor={notesId} className="text-sm font-medium text-ink">Additional Notes (Optional)</label>
          <TextArea
              id={notesId}
              value={notes}
              maxLength={NOTES_LIMIT}
              onChange={(e) => setNotes(e.target.value)}
              placeholder="Add any notes about this replacement..."
              rows={3}
            />
        </div>
      </div>
    </Modal>
  )
}
