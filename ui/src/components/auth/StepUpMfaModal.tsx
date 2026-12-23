import { useEffect, useId, useRef, useState, type FormEvent } from 'react'
import { KeyRound, ShieldCheck } from 'lucide-react'
import { Modal } from '@/components/ui/Modal'
import { Button } from '@/components/ui/Button'
import { MfaCodeInput } from './MfaCodeInput'
import { authApi, mfaCodeProblem, STEP_UP_WINDOW_MINUTES, type AuthApi, type MfaCodeKind } from '@/lib/authApi'
import { UserFacingError } from '@/lib/errors'

interface StepUpMfaFormProps {
  /** What the check unlocks, shown to the user, e.g. "download this report". */
  purpose: string
  /** Why the server asked again, shown above the check. */
  notice?: string | null
  onVerified: (validUntil: number) => void
  onCancel: () => void
  api?: Pick<AuthApi, 'verifyStepUp' | 'verifyStepUpWithPasskey'>
}

/**
 * Only second factors count here (authenticator code, recovery code or passkey); a password
 * alone never opens the step-up window.
 */
export function StepUpMfaForm({ purpose, notice, onVerified, onCancel, api = authApi }: Readonly<StepUpMfaFormProps>) {
  const id = useId()
  const [kind, setKind] = useState<MfaCodeKind>('totp')
  const [code, setCode] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)
  // A ref, not state: two clicks in the same frame both see the old state and would send two checks
  const inFlight = useRef(false)
  // Each attempt gets a number; an answer for an older attempt, or after closing, is dropped
  const attempt = useRef(0)
  const closed = useRef(false)
  const ceremony = useRef<AbortController | null>(null)

  useEffect(() => {
    closed.current = false
    return () => {
      closed.current = true
      ceremony.current?.abort()
    }
  }, [])

  const verify = async (work: (signal: AbortSignal) => Promise<number>) => {
    if (inFlight.current) return
    inFlight.current = true
    const mine = ++attempt.current
    const controller = new AbortController()
    ceremony.current = controller
    setPending(true)
    setError(null)
    try {
      const until = await work(controller.signal)
      if (closed.current || mine !== attempt.current) return
      setCode('')
      onVerified(until)
    } catch (err) {
      if (closed.current || mine !== attempt.current) return
      setError(err instanceof UserFacingError ? err.message : 'The check could not be completed. Try again.')
      setCode('')
    } finally {
      if (ceremony.current === controller) ceremony.current = null
      inFlight.current = false
      if (!closed.current) setPending(false)
    }
  }

  const submitCode = (e: FormEvent) => {
    e.preventDefault()
    if (inFlight.current) return
    const problem = mfaCodeProblem({ kind, code })
    if (problem) {
      setError(problem)
      return
    }
    void verify(() => api.verifyStepUp({ kind, code }))
  }

  const cancel = () => {
    closed.current = true
    ceremony.current?.abort()
    setCode('')
    onCancel()
  }

  const switchKind = () => {
    setKind((k) => (k === 'totp' ? 'recovery' : 'totp'))
    setCode('')
    setError(null)
  }

  return (
    <form onSubmit={submitCode} noValidate aria-busy={pending} className="space-y-4">
      {notice && <p className="rounded-lg bg-warning/10 px-3 py-2 text-sm text-ink">{notice}</p>}
      <p className="text-sm text-ink-soft">
        To {purpose}, confirm it is you. One check is good for {STEP_UP_WINDOW_MINUTES} minutes.
      </p>
      <Button type="button" className="w-full justify-center" disabled={pending} onClick={() => void verify((signal) => api.verifyStepUpWithPasskey(signal))}>
        <KeyRound className="size-4" aria-hidden="true" />
        Use a passkey
      </Button>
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
        <Button type="button" onClick={cancel}>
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
