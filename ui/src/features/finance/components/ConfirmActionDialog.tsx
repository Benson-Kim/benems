import { useId, useState } from 'react'
import { Button } from '@/components/ui/Button'
import { Modal } from '@/components/ui/Modal'
import { TextArea } from '@/components/ui/TextArea'
import { useKept } from '@/components/ui/usePresence'
import { labelClass } from '@/lib/formStyles'
import type { FormWrite } from '../hooks/useWrite'
import { MAX_TEXT, reasonProblem } from '../model/validation'
import type { Confirmation } from '../model/viewModels'
import { ErrorNote } from './parts'

interface Props {
  /** Null keeps the dialog closed. */
  asking: Confirmation | null
  form: Pick<FormWrite, 'busy' | 'error' | 'isOutdated'>
  onConfirm: (text: string) => void
  onClose: () => void
}

/**
 * States what will happen before it does. It stays open until the save is answered and shows a refusal itself,
 * because it covers everything behind it.
 */
export function ConfirmActionDialog({ asking, form, onConfirm, onClose }: Readonly<Props>) {
  const textId = useId()
  const hintId = useId()
  const isOpen = asking !== null
  const shown = useKept(asking)
  const [wasOpen, setWasOpen] = useState(isOpen)
  const [text, setText] = useState('')
  const [problem, setProblem] = useState<string | null>(null)
  if (isOpen !== wasOpen) {
    setWasOpen(isOpen)
    if (isOpen) {
      setText('')
      setProblem(null)
    }
  }

  const confirm = () => {
    const wrong = shown?.asks && !shown.optional ? reasonProblem(text) : null
    setProblem(wrong)
    if (!wrong) onConfirm(text.trim())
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
        {shown?.asks && (
          <div className="space-y-1.5">
            <label htmlFor={textId} className={labelClass}>
              {shown.asks}
            </label>
            <TextArea id={textId} rows={3} maxLength={MAX_TEXT} value={text} disabled={form.busy} aria-describedby={shown.hint ? hintId : undefined} onChange={(e) => setText(e.target.value)} />
            {shown.hint && (
              <p id={hintId} className="text-xs text-ink-soft">
                {shown.hint}
              </p>
            )}
          </div>
        )}
        <ErrorNote message={problem ?? form.error} />
      </div>
    </Modal>
  )
}
