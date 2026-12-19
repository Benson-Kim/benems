import { useState } from 'react'
import { Modal, ModalButton } from '@/components/ui/Modal'

const actionClass = 'rounded-md px-2 py-1 text-sm font-medium text-action hover:bg-action/10 cursor-pointer'

export function RowAction({ label, onClick, danger }: { label: string; onClick: () => void; danger?: boolean }) {
  return (
    <button
      type="button"
      className={danger ? `${actionClass} text-danger hover:bg-danger/10` : actionClass}
      onClick={(e) => {
        e.stopPropagation()
        onClick()
      }}
    >
      {label}
    </button>
  )
}

export function RecordsToggle({ archived, onChange }: { archived: boolean; onChange: (archived: boolean) => void }) {
  return (
    <div role="group" aria-label="Records" className="inline-flex rounded-lg border border-line p-1">
      {[false, true].map((value) => (
        <button
          key={String(value)}
          type="button"
          aria-pressed={archived === value}
          onClick={() => onChange(value)}
          className={`rounded-md px-4 py-1.5 text-sm font-medium cursor-pointer ${
            archived === value ? 'bg-action text-white' : 'text-ink-soft hover:bg-surface-muted'
          }`}
        >
          {value ? 'Archived' : 'Current'}
        </button>
      ))}
    </div>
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
          <ModalButton onClick={onClose}>Cancel</ModalButton>
          <ModalButton
            variant="danger"
            onClick={() => {
              onClose()
              if (record) onConfirm(record)
            }}
          >
            Delete
          </ModalButton>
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
          <ModalButton onClick={close}>Cancel</ModalButton>
          <ModalButton
            variant="primary"
            disabled={!reason.trim()}
            onClick={() => {
              const given = reason.trim()
              close()
              if (record) onConfirm(record, given)
            }}
          >
            {confirmLabel}
          </ModalButton>
        </>
      }
    >
      <div className="space-y-3">
        <p className="text-sm text-ink">{record && explain(record)}</p>
        <div className="space-y-1.5">
          <label htmlFor={fieldId} className="text-sm font-medium text-ink">
            Reason
          </label>
          <textarea
            id={fieldId}
            value={reason}
            maxLength={300}
            onChange={(e) => setReason(e.target.value)}
            placeholder={placeholder}
            rows={3}
            className="w-full resize-none rounded-lg border border-line bg-surface px-3.5 py-2.5 text-sm text-ink placeholder:text-ink-soft focus:border-action focus:outline-none"
          />
        </div>
      </div>
    </Modal>
  )
}
