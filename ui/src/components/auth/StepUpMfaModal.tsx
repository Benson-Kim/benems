import { useEffect, useId, useRef, useState, type FormEvent } from 'react'
import { KeyRound, ShieldCheck } from 'lucide-react'
import { Modal } from '@/components/ui/Modal'
import { Button } from '@/components/ui/Button'
import { MfaCodeInput } from './MfaCodeInput'
import { authApi, mfaCodeProblem, STEP_UP_WINDOW_MINUTES, type AuthApi } from '@/lib/authApi'
import { UserFacingError } from '@/lib/errors'
import { inputClass, labelClass } from '@/lib/formStyles'
import { useSignedInUser } from '@/lib/session'

interface StepUpMfaFormProps {
  /** What the check unlocks, shown to the user, e.g. "download this report". */
  purpose: string
  /** Why the server asked again, shown above the check. */
  notice?: string | null
  /** `validUntil` is null when the check passed without opening a step-up window. */
  onVerified: (validUntil: number | null) => void
  onCancel: () => void
  api?: Pick<AuthApi, 'verifyStepUp' | 'verifyStepUpWithPasskey'>
}

const inSentence = (purpose: string) => purpose.charAt(0).toLowerCase() + purpose.slice(1)

/**
 * Only an authenticator code or a passkey counts here. A password or a recovery code never opens
 * the step-up window, and the server refuses app codes too once a required passkey is enrolled.
 */
export function StepUpMfaForm({ purpose, notice, onVerified, onCancel, api = authApi }: Readonly<StepUpMfaFormProps>) {
  const id = useId()
  const { requiresPasskey, mustEnrollMfa } = useSignedInUser()
  const passkeyOnly = requiresPasskey && !mustEnrollMfa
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

  const verify = async (work: (signal: AbortSignal) => Promise<number | null>) => {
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
    if (inFlight.current || passkeyOnly) return
    const problem = mfaCodeProblem({ kind: 'totp', code })
    if (problem) {
      setError(problem)
      return
    }
    void verify(() => api.verifyStepUp({ kind: 'totp', code }))
  }

  const cancel = () => {
    closed.current = true
    ceremony.current?.abort()
    setCode('')
    onCancel()
  }

  return (
    <form onSubmit={submitCode} noValidate aria-busy={pending} className="space-y-4">
      {notice && <p className="rounded-lg bg-warning/10 px-3 py-2 text-sm text-ink">{notice}</p>}
      <p className="text-sm text-ink-soft">
        To {inSentence(purpose)}, confirm it is you. One check is good for {STEP_UP_WINDOW_MINUTES} minutes.
        {passkeyOnly && ' Your access needs a passkey, so an authenticator app code is not accepted here.'}
      </p>
      <Button type="button" variant={passkeyOnly ? 'primary' : 'secondary'} className="w-full justify-center" autoFocus={passkeyOnly} disabled={pending} onClick={() => void verify((signal) => api.verifyStepUpWithPasskey(signal))}>
        <KeyRound className="size-4" aria-hidden="true" />
        Use a passkey
      </Button>
      {!passkeyOnly && (
        <MfaCodeInput
          kind="totp"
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
      )}
      {!passkeyOnly && <p className="text-xs text-ink-soft">If you no longer have your app, ask an administrator to reset it.</p>}
      {error && (
        <p id={`${id}-error`} role="alert" className="rounded-lg bg-danger/10 px-3 py-2 text-sm text-danger">
          {error}
        </p>
      )}
      <div className="flex justify-end gap-3 border-t border-line pt-4">
        <Button type="button" onClick={cancel}>
          Cancel
        </Button>
        {!passkeyOnly && (
          <Button type="submit" variant="primary" disabled={pending || !code.trim()}>
            {pending ? 'Checking…' : 'Confirm'}
          </Button>
        )}
      </div>
    </form>
  )
}

interface PasswordReauthFormProps {
  purpose: string
  onVerified: () => void
  onCancel: () => void
  api?: Pick<AuthApi, 'reauthenticateWithPassword'>
}

/**
 * Asked only while the account has no second factor yet and the server offers nothing else. It
 * opens no step-up window, so privileged actions still need a second factor.
 */
export function PasswordReauthForm({ purpose, onVerified, onCancel, api = authApi }: Readonly<PasswordReauthFormProps>) {
  const id = useId()
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)
  const inFlight = useRef(false)
  const closed = useRef(false)

  useEffect(() => {
    closed.current = false
    return () => {
      closed.current = true
    }
  }, [])

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    if (inFlight.current || !password) return
    inFlight.current = true
    setPending(true)
    setError(null)
    try {
      await api.reauthenticateWithPassword(password)
      if (closed.current) return
      setPassword('')
      onVerified()
    } catch (err) {
      if (closed.current) return
      setError(err instanceof UserFacingError ? err.message : 'Your password could not be checked. Try again.')
      setPassword('')
    } finally {
      inFlight.current = false
      if (!closed.current) setPending(false)
    }
  }

  return (
    <form onSubmit={(e) => void submit(e)} noValidate aria-busy={pending} className="space-y-4">
      <p className="text-sm text-ink-soft">To {inSentence(purpose)}, confirm your password. You have not set up a second sign-in step yet.</p>
      <div className="space-y-1.5">
        <label htmlFor={id} className={labelClass}>
          Password
        </label>
        <input
          id={id}
          type="password"
          autoComplete="current-password"
          autoFocus
          className={inputClass}
          value={password}
          disabled={pending}
          aria-invalid={error !== null}
          aria-describedby={error ? `${id}-error` : undefined}
          onChange={(e) => {
            setPassword(e.target.value)
            if (error) setError(null)
          }}
        />
      </div>
      {error && (
        <p id={`${id}-error`} role="alert" className="rounded-lg bg-danger/10 px-3 py-2 text-sm text-danger">
          {error}
        </p>
      )}
      <div className="flex justify-end gap-3 border-t border-line pt-4">
        <Button
          type="button"
          onClick={() => {
            closed.current = true
            setPassword('')
            onCancel()
          }}
        >
          Cancel
        </Button>
        <Button type="submit" variant="primary" disabled={pending || !password}>
          {pending ? 'Checking…' : 'Confirm'}
        </Button>
      </div>
    </form>
  )
}

interface StepUpMfaModalProps extends Omit<StepUpMfaFormProps, 'onCancel' | 'api'> {
  open: boolean
  onClose: () => void
  /** The server accepts the password alone; set only for an account that must still enrol. */
  passwordOnly?: boolean
  api?: Pick<AuthApi, 'verifyStepUp' | 'verifyStepUpWithPasskey' | 'reauthenticateWithPassword'>
}

export function StepUpMfaModal({ open, onClose, passwordOnly = false, ...form }: Readonly<StepUpMfaModalProps>) {
  return (
    <Modal open={open} onClose={onClose} title="Confirm it is you" icon={<ShieldCheck className="size-5 text-action" aria-hidden="true" />} size="sm">
      {open &&
        (passwordOnly ? (
          <PasswordReauthForm purpose={form.purpose} api={form.api} onVerified={() => form.onVerified(null)} onCancel={onClose} />
        ) : (
          <StepUpMfaForm {...form} onCancel={onClose} />
        ))}
    </Modal>
  )
}
