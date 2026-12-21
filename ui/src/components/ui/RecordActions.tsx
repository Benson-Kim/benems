import { useState } from 'react'
import { Modal } from '@/components/ui/Modal'
import { Button } from '@/components/ui/Button'
import { Segmented } from '@/components/ui/Segmented'
import { TextArea } from '@/components/ui/TextArea'

export function RowAction({ label, onClick, danger }: { label: string; onClick: () => void; danger?: boolean }) {
  return (
    <Button
      type="button"
      variant={danger ? 'danger-ghost' : 'ghost'}
      size="sm"
      onClick={(e) => {
        e.stopPropagation()
        onClick()
      }}
    >
      {label}
    </Button>
  )
}

export function RecordsToggle({ archived, onChange }: { archived: boolean; onChange: (archived: boolean) => void }) {
  return (
    <Segmented
      aria-label="Records"
      value={archived ? 'Archived' : 'Current'}
      options={['Current', 'Archived'] as const}
      onChange={(v) => onChange(v === 'Archived')}
    />
  )
}

interface DeleteRecordModalProps<T extends { id: string; name: string }> {
  record: T | null
  onClose: () => void
  onConfirm: (record: T) => void
  alsoRemoves?: string | null
}

export function DeleteRecordModal<T extends { id: string; name: string }>({ record, onClose, onConfirm, alsoRemoves }: DeleteRecordModalProps<T>) {
  return (
    <Modal
      open={record !== null}
      onClose={onClose}
      title="Delete for good?"
      size="sm"
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button
            variant="danger"
            onClick={() => {
              onClose()
              if (record) onConfirm(record)
            }}
          >
            Delete
          </Button>
        </>
      }
    >
      <p className="text-sm text-ink">
        {record?.name} ({record?.id}) will be removed from the records{alsoRemoves && `, together with its ${alsoRemoves}`}. This cannot be undone.
      </p>
    </Modal>
  )
}

interface ArchiveRecordModalProps<T extends { id: string; name: string }> {
  record: T | null
  onClose: () => void
  onConfirm: (record: T, reason: string) => void
}

export function ArchiveRecordModal<T extends { id: string; name: string }>({ record, onClose, onConfirm }: ArchiveRecordModalProps<T>) {
  return (
    <ReasonModal
      record={record}
      onClose={onClose}
      onConfirm={onConfirm}
      fieldId="archive-reason"
      title="Archive this record?"
      confirmLabel="Archive"
      placeholder="Why is this record being archived?"
      explain={(r) => `${r.name} (${r.id}) will be hidden from current lists and counts, and cannot be changed until it is restored. Find it under Archived.`}
    />
  )
}

interface ReasonModalProps<T extends { id: string; name: string }> extends ArchiveRecordModalProps<T> {
  fieldId: string
  title: string
  confirmLabel: string
  placeholder: string
  explain: (record: T) => string
}

export function ReasonModal<T extends { id: string; name: string }>({
  record,
  onClose,
  onConfirm,
  fieldId,
  title,
  confirmLabel,
  placeholder,
  explain,
}: ReasonModalProps<T>) {
  const [reason, setReason] = useState('')
  const close = () => {
    setReason('')
    onClose()
  }

  return (
    <Modal
      open={record !== null}
      onClose={close}
      title={title}
      size="sm"
      footer={
        <>
          <Button onClick={close}>Cancel</Button>
          <Button
            variant="primary"
            disabled={!reason.trim()}
            onClick={() => {
              const given = reason.trim()
              close()
              if (record) onConfirm(record, given)
            }}
          >
            {confirmLabel}
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        <p className="text-sm text-ink">{record && explain(record)}</p>
        <div className="space-y-1.5">
          <label htmlFor={fieldId} className="text-sm font-medium text-ink">
            Reason
          </label>
          <TextArea
            id={fieldId}
            value={reason}
            maxLength={300}
            onChange={(e) => setReason(e.target.value)}
            placeholder={placeholder}
            rows={3}
          />
        </div>
      </div>
    </Modal>
  )
}
