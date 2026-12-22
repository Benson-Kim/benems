import { useEffect, useId, useRef, useState } from 'react'
import { Modal } from '@/components/ui/Modal'
import { useKept } from '@/components/ui/usePresence'
import { Button } from '@/components/ui/Button'
import { Segmented } from '@/components/ui/Segmented'
import { TextArea } from '@/components/ui/TextArea'

export function RowAction({ label, onClick, danger, disabled }: { label: string; onClick: () => void; danger?: boolean; disabled?: boolean }) {
  return (
    <Button
      type="button"
      variant={danger ? 'danger-ghost' : 'ghost'}
      size="sm"
      disabled={disabled}
      onClick={(e) => {
        e.stopPropagation()
        if (!disabled) onClick()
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
  alsoRemovesLoading?: boolean
  alsoRemovesError?: boolean
  busy?: boolean
}

export function DeleteRecordModal<T extends { id: string; name: string }>({
  record,
  onClose,
  onConfirm,
  alsoRemoves,
  alsoRemovesLoading = false,
  alsoRemovesError = false,
  busy = false,
}: DeleteRecordModalProps<T>) {
  const shown = useKept(record)
  const submittedRef = useRef(false)
  useEffect(() => {
    submittedRef.current = false
  }, [record])
  return (
    <Modal
      open={record !== null}
      onClose={onClose}
      title="Delete for good?"
      size="sm"
      footer={
        <>
          <Button type="button" onClick={onClose}>Cancel</Button>
          <Button
            type="button"
            variant="danger"
            disabled={!record || alsoRemovesLoading || busy}
            onClick={() => {
              if (!record || alsoRemovesLoading || busy || submittedRef.current) return
              submittedRef.current = true
              onClose()
              onConfirm(record)
            }}
          >
            Delete
          </Button>
        </>
      }
    >
      <div className="space-y-2 text-sm text-ink">
        <p>
          {shown?.name} ({shown?.id}) will be removed from the records{alsoRemoves && `, together with its ${alsoRemoves}`}. This cannot be undone.
        </p>
        {alsoRemovesLoading && <p className="text-xs text-ink-soft">Checking related budget and allocation records…</p>}
        {alsoRemovesError && (
          <p role="alert" className="text-xs text-danger">
            Related budget and allocation records could not be checked. Deleting will still permanently remove any attached records.
          </p>
        )}
      </div>
    </Modal>
  )
}

interface ArchiveRecordModalProps<T extends { id: string; name: string }> {
  record: T | null
  onClose: () => void
  onConfirm: (record: T, reason: string) => void
  busy?: boolean
}

export function ArchiveRecordModal<T extends { id: string; name: string }>({ record, onClose, onConfirm, busy }: ArchiveRecordModalProps<T>) {
  return (
    <ReasonModal
      record={record}
      onClose={onClose}
      onConfirm={onConfirm}
      busy={busy}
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
  busy = false,
}: ReasonModalProps<T>) {
  const shown = useKept(record)
  const submittedRef = useRef(false)
  useEffect(() => {
    submittedRef.current = false
  }, [record])
  const uniqueId = `${fieldId}-${useId()}`
  const [reason, setReason] = useState('')
  const [prevRecordId, setPrevRecordId] = useState(record?.id)
  if (record?.id !== prevRecordId) {
    setPrevRecordId(record?.id)
    if (record) setReason('')
  }

  return (
    <Modal
      open={record !== null}
      onClose={onClose}
      title={title}
      size="sm"
      footer={
        <>
          <Button type="button" onClick={onClose}>Cancel</Button>
          <Button
            type="button"
            variant="primary"
            disabled={!record || busy || !reason.trim()}
            onClick={() => {
              if (!record || busy || submittedRef.current) return
              const given = reason.trim()
              if (!given) return
              submittedRef.current = true
              onClose()
              onConfirm(record, given)
            }}
          >
            {confirmLabel}
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        <p className="text-sm text-ink">{shown && explain(shown)}</p>
        <div className="space-y-1.5">
          <label htmlFor={uniqueId} className="text-sm font-medium text-ink">
            Reason
          </label>
          <TextArea
            id={uniqueId}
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
