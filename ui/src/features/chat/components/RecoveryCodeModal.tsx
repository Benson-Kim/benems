import { useState } from 'react'
import { ErrorNote } from '@/components/records/parts'
import { Button } from '@/components/ui/Button'
import { Modal } from '@/components/ui/Modal'
import { Checkbox } from '@/components/ui/Toggles'
import { useBackup } from '../hooks/useDeviceSteps'

/** Offers a backup, then shows its code once. Nobody else ever has the code, so it cannot be shown again. */
export function RecoveryCodeModal({ onClose }: Readonly<{ onClose: () => void }>) {
  const { form, make, saveCode } = useBackup()
  const [code, setCode] = useState<string | null>(null)
  const [isKept, setIsKept] = useState(false)
  if (code) {
    return (
      <Modal
        open
        onClose={() => isKept && onClose()}
        title="Your recovery code"
        footer={
          <Button variant="primary" disabled={!isKept} onClick={onClose}>
            Done
          </Button>
        }
      >
        <div className="space-y-4 text-sm text-ink">
          <p>Write this down and keep it somewhere safe. It is shown only once, and nobody at KenyaHELP can find it for you.</p>
          <p className="wrap-break-word rounded-lg bg-surface-muted p-4 text-center font-mono text-base">{code}</p>
          <Button size="sm" onClick={() => saveCode(code)}>
            Save as a file
          </Button>
          <div>
            <Checkbox label="I have kept the code" checked={isKept} onChange={(e) => setIsKept(e.target.checked)} />
          </div>
        </div>
      </Modal>
    )
  }
  return (
    <Modal
      open
      onClose={() => !form.busy && onClose()}
      title="Back up your conversations"
      footer={
        <>
          <Button disabled={form.busy} onClick={onClose}>
            Not now
          </Button>
          <Button variant="primary" disabled={form.busy} onClick={() => make(setCode)}>
            {form.busy ? 'Backing up…' : 'Make a backup'}
          </Button>
        </>
      }
    >
      <div className="space-y-3 text-sm text-ink">
        <p>If you lose this browser, a new one cannot read your earlier messages. A backup keeps your newest messages, and the people whose numbers you compared.</p>
        <p>It is encrypted before it leaves this browser. Only the code you get next can open it.</p>
        <p className="text-ink-soft">A new backup takes the place of the last one, and the last code stops working.</p>
        <ErrorNote message={form.error} />
        {form.modal}
      </div>
    </Modal>
  )
}
