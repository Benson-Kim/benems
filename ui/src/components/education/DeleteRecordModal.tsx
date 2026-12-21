import { AlertTriangle, Trash2 } from 'lucide-react'
import { Modal } from '@/components/ui/Modal'
import type { AcademicRecord } from '@/lib/educationTypes'
import { Button } from '@/components/ui/Button'
import { useKept } from '@/components/ui/usePresence'

interface Props {
  record: AcademicRecord | null
  beneficiaryName: string
  onClose: () => void
  onDelete: () => void
}

export function DeleteRecordModal({ record: current, beneficiaryName, onClose, onDelete }: Readonly<Props>) {
  // Kept while the dialog animates closed after the parent clears it
  const record = useKept(current)
  if (!record) return null

  return (
    <Modal
      open={!!current}
      onClose={onClose}
      title="Delete Academic Record"
      size="sm"
      footer={
        <>
          <Button type="button" variant="secondary" onClick={onClose}>Cancel</Button>
          <Button type="button" variant="danger" disabled={!current} onClick={() => { if (current) onDelete() }}>
            <span className="flex items-center gap-2">
              <Trash2 className="size-4" /> Delete Record
            </span>
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <div className="flex items-start gap-2.5 rounded-lg border border-brand-red/20 bg-brand-red/5 px-4 py-3">
          <AlertTriangle className="mt-0.5 size-4 shrink-0 text-brand-red" />
          <div className="text-sm">
            <p className="font-medium text-ink">Are you sure you want to delete this academic record?</p>
            <p className="mt-0.5 text-ink-soft">
              This action cannot be undone and will permanently remove this record along with its subjects, teacher
              comments, and observations.
            </p>
          </div>
        </div>

        <div className="rounded-lg border border-line p-4">
          <div className="flex items-center justify-between text-sm">
            <span className="font-semibold text-ink">
              {record.level} &middot; {record.term} &middot; {record.academicYear}
            </span>
            <span className="rounded-md bg-action/10 px-2 py-0.5 text-xs font-medium text-action">
              {record.averageGrade}
            </span>
          </div>
          <p className="mt-1 text-sm text-ink-soft">Recorded by {record.recordedBy} on {record.recordDate}</p>
        </div>

        <p className="text-sm text-ink-soft">
          This record will be removed from <span className="font-medium text-ink">{beneficiaryName}</span>'s
          academic history.
        </p>
      </div>
    </Modal>
  )
}
