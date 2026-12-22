import { useId, useState } from 'react'
import { Info } from 'lucide-react'
import { Modal } from '@/components/ui/Modal'
import { DocumentSummaryCard } from './DocumentSummaryCard'
import type { Doc, DocumentCategory } from '@/lib/types'
import { documentCategories } from '@/lib/types'
import { Button } from '@/components/ui/Button'
import { useKept } from '@/components/ui/usePresence'
import { Select } from '@/components/ui/Select'

interface MoveDocumentModalProps {
  doc: Doc | null
  onClose: () => void
  onMove: (category: DocumentCategory) => void
}

export function MoveDocumentModal({ doc: current, onClose, onMove }: MoveDocumentModalProps) {
  // Kept while the dialog animates closed after the parent clears it
  const doc = useKept(current)
  const categoryId = useId()
  const [category, setCategory] = useState<DocumentCategory | ''>('')

  const [prevDocId, setPrevDocId] = useState(current?.id)
  if (current?.id !== prevDocId) {
    setPrevDocId(current?.id)
    if (current) setCategory('')
  }

  if (!doc) return null

  const options = documentCategories.filter((c) => c !== doc.category)

  return (
    <Modal
      open={!!current}
      onClose={onClose}
      title="Move Document to Another Category"
      footer={
        <>
          <Button type="button" variant="secondary" onClick={onClose}>Cancel</Button>
          <Button
            type="button"
            variant="primary"
            disabled={!current || !category || category === doc.category}
            onClick={() => {
              if (!current || !category || category === doc.category) return
              onMove(category)
            }}
          >
            Move Document
          </Button>
        </>
      }
    >
      <div className="space-y-5">
        <p className="text-sm text-ink-soft">
          Select a new category for this document. The document will be moved to the selected category.
        </p>

        <div className="space-y-1.5">
          <p className="text-sm font-medium text-ink">Document to Move</p>
          <DocumentSummaryCard name={doc.name} meta={`Uploaded on ${doc.date} · ${doc.size}`} />
        </div>

        <div className="space-y-1.5">
          <p className="text-sm font-medium text-ink">Current Category</p>
          <span className="inline-flex rounded-md bg-action/10 px-2.5 py-1 text-sm font-medium text-action">
            {doc.category}
          </span>
        </div>

        <div className="space-y-1.5">
          <label htmlFor={categoryId} className="text-sm font-medium text-ink">
            New Category <span className="text-brand-red">*</span>
          </label>
          <Select
            id={categoryId}
            value={category}
            onChange={(v) => setCategory(v as DocumentCategory | '')}
          >
            <option value="" disabled>Select new category</option>
            {options.map((c) => (
              <option key={c} value={c}>{c}</option>
            ))}
          </Select>
        </div>

        <div className="flex items-start gap-2.5 rounded-lg bg-action/5 px-4 py-3">
          <Info className="mt-0.5 size-4 shrink-0 text-action" />
          <p className="text-sm text-action">
            The document will be moved to the selected category. Its details and file will remain unchanged.
          </p>
        </div>
      </div>
    </Modal>
  )
}
