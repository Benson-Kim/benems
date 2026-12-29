import { useEffect, useId, useRef, useState } from 'react'
import { Modal } from '@/components/ui/Modal'
import { useKept } from '@/components/ui/usePresence'
import { Button } from '@/components/ui/Button'
import { Segmented } from '@/components/ui/Segmented'
import { TextArea } from '@/components/ui/TextArea'

interface RowActionProps {
  label: string
  onClick: () => void
  danger?: boolean
  disabled?: boolean
  /** For an action that shows or hides something: whether it is shown now. */
  expanded?: boolean
}

export function RowAction({ label, onClick, danger, disabled, expanded }: Readonly<RowActionProps>) {
  return (
    <Button
      type="button"
      variant={danger ? 'danger-ghost' : 'ghost'}
      size="sm"
      disabled={disabled}
      aria-expanded={expanded}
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

export const minReason = 3
export const maxReason = 500

interface ReasonRequest<T extends { id: string; name: string }> {
  record: T | null
  onClose: () => void
  /** Resolves to false when the change was refused, so the dialog stays open with what was typed. */
  onConfirm: (record: T, reason: string) => Promise<boolean>
  busy?: boolean
  /** Why the last attempt was refused; shown only after an attempt made in this dialog. */
  refusal?: string | null
  maxLength?: number
}

export function ArchiveRecordModal<T extends { id: string; name: string; code?: string }>(props: Readonly<ReasonRequest<T>>) {
  return (
    <ReasonModal
      {...props}
      fieldId="archive-reason"
      title="Archive this record?"
      confirmLabel="Archive"
      placeholder="Why is this record being archived?"
      explain={(r) => `${r.name} (${r.code ?? r.id}) will be hidden from current lists and counts, and cannot be changed until it is restored. Find it under Archived.`}
    />
  )
}

interface ReasonModalProps<T extends { id: string; name: string }> extends ReasonRequest<T> {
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
  refusal,
  maxLength = maxReason,
}: Readonly<ReasonModalProps<T>>) {
  const shown = useKept(record)
  const uniqueId = `${fieldId}-${useId()}`
  const sendingRef = useRef(false)
  const [sending, setSending] = useState(false)
  // Kept with the record they belong to, so another record starts with an empty reason
  const [draft, setDraft] = useState({ recordId: '', reason: '', refused: false })
  const { reason, refused } = draft.recordId === shown?.id ? draft : { reason: '', refused: false }
  const given = reason.trim()
  const waiting = busy || sending

  const finish = () => {
    setDraft({ recordId: '', reason: '', refused: false })
    onClose()
  }
  const close = () => {
    if (!sendingRef.current) finish()
  }
  const confirm = async () => {
    if (!record || waiting || sendingRef.current || given.length < minReason) return
    sendingRef.current = true
    setSending(true)
    setDraft({ recordId: record.id, reason, refused: false })
    const accepted = await onConfirm(record, given).catch(() => false)
    sendingRef.current = false
    setSending(false)
    if (accepted) finish()
    else setDraft({ recordId: record.id, reason, refused: true })
  }

  return (
    <Modal
      open={record !== null}
      onClose={close}
      title={title}
      size="sm"
      footer={
        <>
          <Button type="button" disabled={sending} onClick={close}>Cancel</Button>
          <Button type="button" variant="primary" disabled={!record || waiting || given.length < minReason} onClick={() => void confirm()}>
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
            minLength={minReason}
            maxLength={maxLength}
            disabled={sending}
            onChange={(e) => setDraft({ recordId: shown?.id ?? '', reason: e.target.value, refused: false })}
            placeholder={placeholder}
            rows={3}
          />
          {given.length > 0 && given.length < minReason && (
            <p className="text-xs text-ink-soft">Write at least {minReason} characters.</p>
          )}
        </div>
        {refused && <p role="alert" className="text-sm text-danger">{refusal ?? 'That did not work. Try again.'}</p>}
      </div>
    </Modal>
  )
}
