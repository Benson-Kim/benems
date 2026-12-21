import { useState } from 'react'
import { Info } from 'lucide-react'
import { Modal } from '@/components/ui/Modal'
import { DocumentSummaryCard } from './DocumentSummaryCard'
import type { Doc } from '@/lib/types'
import { documentCategories } from '@/lib/types'
import { Button } from '@/components/ui/Button'
import { useKept } from '@/components/ui/usePresence'
import { Select } from '@/components/ui/Select'

interface MoveDocumentModalProps {
  doc: Doc | null
  onClose: () => void
  onMove: (category: string) => void
}

export function MoveDocumentModal({ doc: current, onClose, onMove }: MoveDocumentModalProps) {
  // Kept while the dialog animates closed after the parent clears it
  const doc = useKept(current)
  const [category, setCategory] = useState('')

  if (!doc) return null

  const handleClose = () => {
    setCategory('')
    onClose()
  }

  const options = documentCategories.filter((c) => c !== doc.category)

  return (
    <Modal
      open={!!current}
      onClose={handleClose}
      title="Move Document to Another Category"
      footer={
        <>
          <Button variant="secondary" onClick={handleClose}>Cancel</Button>
          <Button variant="primary" disabled={!category} onClick={() => onMove(category)}>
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
          <label className="text-sm font-medium text-ink">
            New Category <span className="text-brand-red">*</span>
          </label>
          <Select
            value={category}
            onChange={(v) => setCategory(v)}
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
