import { useId, useState } from 'react'
import { Button } from '@/components/ui/Button'
import { Modal } from '@/components/ui/Modal'
import { TextArea } from '@/components/ui/TextArea'
import { useKept } from '@/components/ui/usePresence'
import { labelClass } from '@/lib/formStyles'
import type { FormWrite } from '../hooks/useWrite'
import { MAX_REASON, reasonProblem } from '../model/validation'
import type { Confirmation } from '../model/viewModels'
import { ErrorNote } from './parts'

interface Props {
  /** Null keeps the dialog closed. */
  asking: Confirmation | null
  form: Pick<FormWrite, 'busy' | 'error' | 'isOutdated'>
  onConfirm: (reason: string) => void
  onClose: () => void
}

/**
 * States what will happen before it does. It stays open until the save is answered and shows a refusal itself,
 * because it covers everything behind it.
 */
export function ConfirmActionDialog({ asking, form, onConfirm, onClose }: Readonly<Props>) {
  const reasonId = useId()
  const isOpen = asking !== null
  const shown = useKept(asking)
  const [wasOpen, setWasOpen] = useState(isOpen)
  const [reason, setReason] = useState('')
  const [problem, setProblem] = useState<string | null>(null)
  if (isOpen !== wasOpen) {
    setWasOpen(isOpen)
    if (isOpen) {
      setReason('')
      setProblem(null)
    }
  }

  const confirm = () => {
    const wrong = shown?.needsReason ? reasonProblem(reason) : null
    setProblem(wrong)
    if (!wrong) onConfirm(reason.trim())
  }

  return (
    <Modal
      open={isOpen}
      onClose={() => !form.busy && onClose()}
      title={shown?.title ?? ''}
      size="sm"
      footer={
        <>
          <Button disabled={form.busy} onClick={onClose}>
            {form.isOutdated ? 'Close' : 'Go back'}
          </Button>
          <Button variant={shown?.permanent ? 'danger' : 'primary'} disabled={!isOpen || form.busy || form.isOutdated} onClick={confirm}>
            {form.busy ? 'Saving…' : shown?.confirm}
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        <p className="text-sm text-ink">{shown?.consequence}</p>
        {shown?.needsReason && (
          <div className="space-y-1.5">
            <label htmlFor={reasonId} className={labelClass}>
              Reason
            </label>
            <TextArea id={reasonId} rows={3} maxLength={MAX_REASON} value={reason} disabled={form.busy} onChange={(e) => setReason(e.target.value)} />
          </div>
        )}
        <ErrorNote message={problem ?? form.error} />
      </div>
    </Modal>
  )
}
