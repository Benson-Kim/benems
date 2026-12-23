import { useId, useRef, useState, type FormEvent } from 'react'
import { ShieldCheck } from 'lucide-react'
import { Modal } from '@/components/ui/Modal'
import { Button } from '@/components/ui/Button'
import { MfaCodeInput } from './MfaCodeInput'
import { authApi, mfaCodeProblem, STEP_UP_WINDOW_MINUTES, type AuthApi, type MfaCodeKind } from '@/lib/authApi'
import { UserFacingError } from '@/lib/errors'

interface StepUpMfaFormProps {
  /** What the check unlocks, shown to the user, e.g. "download this report". */
  purpose: string
  onVerified: (validUntil: number) => void
  onCancel: () => void
  api?: Pick<AuthApi, 'verifyStepUp'>
}

export function StepUpMfaForm({ purpose, onVerified, onCancel, api = authApi }: Readonly<StepUpMfaFormProps>) {
  const id = useId()
  const [kind, setKind] = useState<MfaCodeKind>('totp')
  const [code, setCode] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)
  // A ref, not state: two clicks in the same frame both see the old state and would send two codes
  const inFlight = useRef(false)

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    if (inFlight.current) return
    const problem = mfaCodeProblem({ kind, code })
    if (problem) {
      setError(problem)
      return
    }
    inFlight.current = true
    setPending(true)
    setError(null)
    try {
      onVerified(await api.verifyStepUp({ kind, code }))
    } catch (err) {
      setError(err instanceof UserFacingError ? err.message : 'The code could not be checked. Try again.')
      setCode('')
    } finally {
      inFlight.current = false
      setPending(false)
    }
  }

  const switchKind = () => {
    setKind((k) => (k === 'totp' ? 'recovery' : 'totp'))
    setCode('')
    setError(null)
  }

  return (
    <form onSubmit={(e) => void submit(e)} noValidate className="space-y-4">
      <p className="text-sm text-ink-soft">
        To {purpose}, confirm it is you. One check is good for {STEP_UP_WINDOW_MINUTES} minutes.
      </p>
      <MfaCodeInput
        kind={kind}
        value={code}
        autoFocus
        invalid={error !== null}
        describedBy={error ? `${id}-error` : undefined}
        disabled={pending}
        onChange={(v) => {
          setCode(v)
          if (error) setError(null)
        }}
      />
      {error && (
        <p id={`${id}-error`} role="alert" className="rounded-lg bg-danger/10 px-3 py-2 text-sm text-danger">
          {error}
        </p>
      )}
      <button type="button" onClick={switchKind} className="text-xs font-medium text-action hover:underline">
        {kind === 'totp' ? 'Use a recovery code instead' : 'Use my authenticator app instead'}
      </button>
      <div className="flex justify-end gap-3 border-t border-line pt-4">
        <Button type="button" onClick={onCancel} disabled={pending}>
          Cancel
        </Button>
        <Button type="submit" variant="primary" disabled={pending || !code.trim()}>
          {pending ? 'Checking…' : 'Confirm'}
        </Button>
      </div>
    </form>
  )
}

interface StepUpMfaModalProps extends Omit<StepUpMfaFormProps, 'onCancel'> {
  open: boolean
  onClose: () => void
}

export function StepUpMfaModal({ open, onClose, ...form }: Readonly<StepUpMfaModalProps>) {
  return (
    <Modal open={open} onClose={onClose} title="Confirm it is you" icon={<ShieldCheck className="size-5 text-action" aria-hidden="true" />} size="sm">
      {open && <StepUpMfaForm {...form} onCancel={onClose} />}
    </Modal>
  )
}
