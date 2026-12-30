import { useEffect, useId, useLayoutEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { Link, Navigate, useLocation, useNavigate } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Copy, Download, Eye, EyeOff, KeyRound, Laptop, LifeBuoy, ShieldAlert, ShieldCheck, Smartphone, UserPlus } from 'lucide-react'
import { Button } from '@/components/ui/Button'
import { Modal } from '@/components/ui/Modal'
import { inputClass, labelClass } from '@/lib/formStyles'
import { useSignedInUser } from '@/lib/session'
import { StepUpRequiredError, UserFacingError } from '@/lib/errors'
import { formatDateTime } from '@/lib/dates'
import { can } from '@/lib/permissions'
import { useIntentIdempotencyKey, useKeyedIdempotency } from '@/lib/idempotency'
import { useSubmitLock } from '@/lib/useSubmitLock'
import { readHandedNotice, toSafePostLoginPath } from '@/lib/routeState'
import {
  authApi,
  emailProblem,
  INVITATION_REFUSED,
  InvitationError,
  isWellFormedInvitationToken,
  isWellFormedResetKey,
  ResetLinkError,
  RESET_REFUSED,
  MIN_PASSWORD_LENGTH,
  mfaCodeProblem,
  passwordProblem,
  recoveryReasonProblem,
  type ActiveSession,
  type AuthApi,
  type MfaCodeKind,
  type MfaRecoveryRequest,
  type TotpSetup,
} from '@/lib/authApi'
import {
  acceptInvite,
  completeMfaSignIn,
  copyRecoveryCodes,
  downloadRecoveryCodes,
  extractInviteToken,
  extractResetKey,
  markServerSignOutIncomplete,
  SIGN_OUT_INCOMPLETE_NOTICE,
  takeServerSignOutIncomplete,
  PASSWORD_FORGOTTEN_PATH,
  PASSWORD_RESET_PATH,
  scrubInviteAddress,
  signInWithPasskey,
  completeMfaSignInWithPasskey,
  signInWithPassword,
  type FromState,
  type PasswordStep,
  type RecoveryCodesDownload,
} from '@/lib/authFlows'
import { useStepUpGate } from '@/components/auth/useStepUpGate'
import { MfaCodeInput } from '@/components/auth/MfaCodeInput'
import { QrCodeSvg } from '@/components/auth/QrCodeSvg'

const shown = (err: unknown, fallback: string) => (err instanceof UserFacingError ? err.message : fallback)

const isAbort = (err: unknown) => err instanceof DOMException && err.name === 'AbortError'

const appPath = (path: string) => `${import.meta.env.BASE_URL.replace(/\/$/, '')}${path}`

interface ApiProp {
  /** Swappable for tests; the app uses the shared client. */
  api?: AuthApi
}

function Alert({ children }: { children: ReactNode }) {
  return (
    <p role="alert" className="rounded-lg bg-danger/10 px-3 py-2 text-sm text-danger">
      {children}
    </p>
  )
}

function Notice({ children }: { children: ReactNode }) {
  return (
    <p role="status" className="rounded-lg bg-success/10 px-3 py-2 text-sm text-success">
      {children}
    </p>
  )
}

/** Aborts the passkey ceremony in flight when the page goes away, so the browser prompt closes with it. */
function useCeremony() {
  const current = useRef<AbortController | null>(null)
  useEffect(() => () => current.current?.abort(), [])
  return () => {
    current.current?.abort()
    current.current = new AbortController()
    return current.current.signal
  }
}

interface PasswordInputProps {
  label: string
  value: string
  onChange: (value: string) => void
  autoComplete: string
  invalid: boolean
  visible: boolean
  onToggleVisible: () => void
  disabled?: boolean
  minLength?: number
}

function PasswordInput({ label, value, onChange, autoComplete, invalid, visible, onToggleVisible, disabled, minLength }: PasswordInputProps) {
  const id = useId()
  return (
    <div className="space-y-1.5">
      <label htmlFor={id} className={labelClass}>
        {label}
      </label>
      <div className="relative">
        <input
          id={id}
          type={visible ? 'text' : 'password'}
          autoComplete={autoComplete}
          spellCheck={false}
          autoCapitalize="none"
          maxLength={128}
          minLength={minLength}
          aria-invalid={invalid}
          className={`${inputClass} pr-9`}
          value={value}
          disabled={disabled}
          onChange={(e) => onChange(e.target.value)}
        />
        <button
          type="button"
          disabled={disabled}
          aria-label={visible ? `Hide ${label.toLowerCase()}` : `Show ${label.toLowerCase()}`}
          aria-pressed={visible}
          onClick={onToggleVisible}
          className="absolute right-2 top-1/2 -translate-y-1/2 rounded p-1 text-ink-soft hover:bg-surface-muted hover:text-ink disabled:opacity-40"
        >
          {visible ? <EyeOff className="size-3.5" aria-hidden="true" /> : <Eye className="size-3.5" aria-hidden="true" />}
        </button>
      </div>
    </div>
  )
}

export function LoginPage({ api = authApi }: Readonly<ApiProp>) {
  const navigate = useNavigate()
  const location = useLocation()
  const destination = toSafePostLoginPath((location.state as FromState | null)?.from)
  const user = useSignedInUser()
  // Only a visitor who arrives signed in is sent on; a sign-in completing here navigates itself
  const [arrivedSignedIn] = useState(user.authenticated)
  const [handed] = useState(() => (takeServerSignOutIncomplete() ? { tone: 'alert' as const, text: SIGN_OUT_INCOMPLETE_NOTICE } : readHandedNotice(location.state)))
  const emailId = useId()
  const [step, setStep] = useState<'credentials' | 'mfa'>('credentials')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [kind, setKind] = useState<MfaCodeKind>('totp')
  const [code, setCode] = useState('')
  const [secondFactors, setSecondFactors] = useState<readonly string[]>([])
  const [error, setError] = useState<string | null>(null)
  const { run, busy } = useSubmitLock()
  const ceremony = useCeremony()

  const finish = (outcome: PasswordStep) => {
    setPassword('')
    setCode('')
    if (outcome === 'mfa') {
      setStep('mfa')
      return
    }
    void navigate(outcome === 'enroll' ? '/mfa/setup' : destination, { replace: true })
  }

  const attempt = (work: () => Promise<PasswordStep>) =>
    void run(async () => {
      setError(null)
      try {
        finish(await work())
      } catch (err) {
        if (isAbort(err)) return
        setError(shown(err, 'Sign-in failed. Try again.'))
        setCode('')
      }
    })

  const submitCredentials = (e: FormEvent) => {
    e.preventDefault()
    setShowPassword(false)
    const problem = email.trim() || password ? (emailProblem(email) ?? (password ? null : 'Enter your password.')) : 'Enter your email address and your password.'
    if (problem) {
      setError(problem)
      return
    }
    attempt(() => signInWithPassword(api, email, password, setSecondFactors))
  }

  const submitCode = (e: FormEvent) => {
    e.preventDefault()
    const problem = mfaCodeProblem({ kind, code })
    if (problem) {
      setError(problem)
      return
    }
    attempt(() => completeMfaSignIn(api, { kind, code }))
  }

  if (arrivedSignedIn) return <Navigate to={destination} replace />

  return (
    <div className="mx-auto max-w-md space-y-6 py-8">
      <div className="space-y-1 text-center">
        <h1 className="text-2xl font-bold text-ink">Sign in to BeneMS</h1>
        <p className="text-sm text-ink-soft">Use your passkey, or your email and password with your authenticator app.</p>
      </div>

      {step === 'credentials' ? (
        <section aria-busy={busy} className="space-y-4 rounded-xl border border-line bg-surface p-6">
          <Button type="button" variant="primary" className="w-full justify-center" disabled={busy} onClick={() => attempt(() => signInWithPasskey(api, ceremony()))}>
            <KeyRound className="size-4" aria-hidden="true" />
            Sign in with a passkey
          </Button>

          <div className="relative text-center text-xs text-ink-soft">
            <span className="bg-surface px-2">or use your password and authenticator app</span>
          </div>

          <form onSubmit={submitCredentials} noValidate className="space-y-4">
            {handed && !error && (handed.tone === 'alert' ? <Alert>{handed.text}</Alert> : <Notice>{handed.text}</Notice>)}
            {error && <Alert>{error}</Alert>}
            <div className="space-y-1.5">
              <label htmlFor={emailId} className={labelClass}>
                Email address
              </label>
              <input
                id={emailId}
                type="email"
                autoComplete="username webauthn"
                autoCapitalize="none"
                spellCheck={false}
                maxLength={254}
                aria-invalid={error !== null && emailProblem(email) !== null}
                className={inputClass}
                value={email}
                disabled={busy}
                onChange={(e) => {
                  setEmail(e.target.value)
                  if (error) setError(null)
                }}
                placeholder="name@kenyahelp.org"
              />
            </div>
            <PasswordInput
              label="Password"
              autoComplete="current-password"
              value={password}
              visible={showPassword}
              onToggleVisible={() => setShowPassword((v) => !v)}
              invalid={error !== null && !password}
              disabled={busy}
              onChange={(v) => {
                setPassword(v)
                if (error) setError(null)
              }}
            />
            <Button type="submit" className="w-full justify-center" disabled={busy}>
              {busy ? 'Signing in…' : 'Continue'}
            </Button>
          </form>

          <div className="flex flex-wrap justify-between gap-x-4 gap-y-2 border-t border-line pt-3 text-xs">
            <Link to={PASSWORD_FORGOTTEN_PATH} className="font-medium text-action hover:underline">
              Forgotten your password?
            </Link>
            <Link to="/mfa/recovery" className="font-medium text-action hover:underline">
              Lost your authenticator app or passkey?
            </Link>
          </div>
        </section>
      ) : (
        <form onSubmit={submitCode} noValidate aria-busy={busy} className="space-y-4 rounded-xl border border-line bg-surface p-6">
          <h2 className="flex items-center gap-2 text-sm font-semibold text-ink">
            <Smartphone className="size-4 text-action" aria-hidden="true" />
            Second step
          </h2>
          {error && <Alert>{error}</Alert>}
          {secondFactors.includes('webauthn') && (
            <Button type="button" className="w-full justify-center" disabled={busy} onClick={() => attempt(() => completeMfaSignInWithPasskey(api, ceremony()))}>
              <KeyRound className="size-4" aria-hidden="true" />
              Use a passkey
            </Button>
          )}
          <MfaCodeInput
            kind={kind}
            value={code}
            invalid={error !== null}
            disabled={busy}
            onChange={(v) => {
              setCode(v)
              if (error) setError(null)
            }}
          />
          <button
            type="button"
            className="text-xs font-medium text-action hover:underline"
            onClick={() => {
              setKind((k) => (k === 'totp' ? 'recovery' : 'totp'))
              setCode('')
              setError(null)
            }}
          >
            {kind === 'totp' ? 'Use a recovery code instead' : 'Use my authenticator app instead'}
          </button>
          <div className="flex justify-between gap-3">
            <Button
              type="button"
              disabled={busy}
              onClick={() => {
                setStep('credentials')
                setCode('')
                setError(null)
              }}
            >
              Back
            </Button>
            <Button type="submit" variant="primary" disabled={busy || !code.trim()}>
              {busy ? 'Checking…' : 'Verify and sign in'}
            </Button>
          </div>
        </form>
      )}
    </div>
  )
}

/** Serves `/invite#token=…`, `/invite?token=…` and the older `/invite/:token`. */
export function InviteAcceptPage({ api = authApi }: Readonly<ApiProp>) {
  const navigate = useNavigate()
  const location = useLocation()
  // Read once: the address is scrubbed straight after, so later renders must not depend on it
  const [token, setToken] = useState(() => extractInviteToken(location))
  const nameId = useId()
  const [displayName, setDisplayName] = useState('')
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [showPasswords, setShowPasswords] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [linkDead, setLinkDead] = useState(() => !isWellFormedInvitationToken(token))
  const { run, busy } = useSubmitLock()
  const disabled = linkDead || busy

  // The token must not stay in the address bar, history, screenshots or a shared link
  useLayoutEffect(() => {
    scrubInviteAddress(window, appPath('/invite'))
  }, [])

  const handleAccept = (e: FormEvent) => {
    e.preventDefault()
    setShowPasswords(false)
    if (linkDead) return
    const problem = (displayName.trim() ? null : 'Enter your name, so that others know who you are.') ?? passwordProblem(password) ?? (password === confirm ? null : 'The two passwords do not match.')
    if (problem) {
      setError(problem)
      return
    }
    void run(async () => {
      setError(null)
      try {
        const next = await acceptInvite(api, token, password, confirm, displayName)
        setToken('')
        setPassword('')
        setConfirm('')
        void navigate(next.to, { replace: true, state: next.state })
      } catch (err) {
        if (err instanceof InvitationError) {
          setLinkDead(true)
          setToken('')
        }
        setError(shown(err, 'The invitation could not be accepted. Try again.'))
      }
    })
  }

  const clearError = () => {
    if (error && !linkDead) setError(null)
  }

  return (
    <div className="mx-auto max-w-md space-y-6 py-8">
      <div className="space-y-1">
        <h1 className="flex items-center gap-2 text-2xl font-bold text-ink">
          <UserPlus className="size-6 text-action" aria-hidden="true" />
          Accept invitation
        </h1>
        <p className="text-sm text-ink-soft">Set a password for your account. Next you will set up your authenticator app or a passkey.</p>
      </div>

      <form onSubmit={handleAccept} noValidate aria-busy={busy} className="space-y-4 rounded-xl border border-line bg-surface p-6">
        {linkDead && !error && <Alert>{INVITATION_REFUSED}</Alert>}
        {error && <Alert>{error}</Alert>}
        <div className="space-y-1.5">
          <label htmlFor={nameId} className={labelClass}>
            Your name
          </label>
          <input id={nameId} autoComplete="name" maxLength={120} className={inputClass} value={displayName} disabled={disabled} onChange={(e) => setDisplayName(e.target.value)} />
        </div>
        <PasswordInput
          label={`New password (${MIN_PASSWORD_LENGTH}+ characters)`}
          autoComplete="new-password"
          minLength={MIN_PASSWORD_LENGTH}
          value={password}
          visible={showPasswords}
          onToggleVisible={() => setShowPasswords((v) => !v)}
          invalid={error !== null && passwordProblem(password) !== null}
          disabled={disabled}
          onChange={(v) => {
            setPassword(v)
            clearError()
          }}
        />
        <PasswordInput
          label="Confirm password"
          autoComplete="new-password"
          value={confirm}
          visible={showPasswords}
          onToggleVisible={() => setShowPasswords((v) => !v)}
          invalid={error !== null && password !== confirm}
          disabled={disabled}
          onChange={(v) => {
            setConfirm(v)
            clearError()
          }}
        />
        <Button type="submit" variant="primary" className="w-full justify-center" disabled={disabled}>
          {busy ? 'Setting password…' : 'Set password and continue'}
        </Button>
        {linkDead && (
          <Link to="/login" className="block text-center text-xs font-medium text-action hover:underline">
            Go to sign in
          </Link>
        )}
      </form>
    </div>
  )
}

export function PasswordForgottenPage({ api = authApi }: Readonly<ApiProp>) {
  const emailId = useId()
  const [email, setEmail] = useState('')
  const [askedFor, setAskedFor] = useState('')
  const [error, setError] = useState<string | null>(null)
  const { run, busy } = useSubmitLock()

  const submit = (e: FormEvent) => {
    e.preventDefault()
    void run(async () => {
      setError(null)
      setAskedFor('')
      try {
        await api.requestPasswordReset(email)
        setAskedFor(email.trim())
      } catch (err) {
        setError(shown(err, 'The link could not be requested. Try again.'))
      }
    })
  }

  return (
    <div className="mx-auto max-w-md space-y-6 py-8">
      <div className="space-y-1">
        <h1 className="flex items-center gap-2 text-2xl font-bold text-ink">
          <KeyRound className="size-6 text-action" aria-hidden="true" />
          Forgotten your password?
        </h1>
        <p className="text-sm text-ink-soft">Enter the email address you sign in with. A link to choose a new password is sent there.</p>
      </div>

      <form onSubmit={submit} noValidate aria-busy={busy} className="space-y-4 rounded-xl border border-line bg-surface p-6">
        {error && <Alert>{error}</Alert>}
        {askedFor && (
          <Notice>
            If {askedFor} has an account, the link is on its way. It works for 30 minutes. If nothing arrives, look in your spam folder and check the address below.
          </Notice>
        )}
        <div className="space-y-1.5">
          <label htmlFor={emailId} className={labelClass}>
            Email address
          </label>
          <input
            id={emailId}
            type="email"
            autoComplete="username"
            autoCapitalize="none"
            spellCheck={false}
            maxLength={254}
            aria-invalid={error !== null && emailProblem(email) !== null}
            className={inputClass}
            value={email}
            disabled={busy}
            onChange={(e) => {
              setEmail(e.target.value)
              if (error) setError(null)
            }}
            placeholder="name@kenyahelp.org"
          />
        </div>
        <Button type="submit" variant="primary" className="w-full justify-center" disabled={busy}>
          {busy ? 'Sending…' : askedFor ? 'Send it again' : 'Email me a link'}
        </Button>
        <Link to="/login" className="block text-center text-xs font-medium text-action hover:underline">
          Go to sign in
        </Link>
      </form>
    </div>
  )
}

export function PasswordResetPage({ api = authApi }: Readonly<ApiProp>) {
  const navigate = useNavigate()
  const location = useLocation()
  // Read once: the address is scrubbed straight after, so later renders must not depend on it
  const [key, setKey] = useState(() => extractResetKey(location))
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [showPasswords, setShowPasswords] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [linkDead, setLinkDead] = useState(() => !isWellFormedResetKey(key))
  const { run, busy } = useSubmitLock()
  const disabled = linkDead || busy

  // The key must not stay in the address bar, history, screenshots or a shared link
  useLayoutEffect(() => {
    scrubInviteAddress(window, appPath(PASSWORD_RESET_PATH))
  }, [])

  // A used or expired link is refused before the person types a new password; an unreachable server leaves it to the submit
  useEffect(() => {
    if (!isWellFormedResetKey(key)) return
    const controller = new AbortController()
    api.checkResetKey(key, controller.signal).then(
      (usable) => {
        if (!usable && !controller.signal.aborted) setLinkDead(true)
      },
      () => undefined,
    )
    return () => controller.abort()
  }, [api, key])

  const submit = (e: FormEvent) => {
    e.preventDefault()
    setShowPasswords(false)
    if (linkDead) return
    const problem = passwordProblem(password) ?? (password === confirm ? null : 'The two passwords do not match.')
    if (problem) {
      setError(problem)
      return
    }
    void run(async () => {
      setError(null)
      try {
        await api.resetPassword(key, password)
        setKey('')
        setPassword('')
        setConfirm('')
        void navigate('/login', { replace: true, state: { notice: { tone: 'status', text: 'Your password has been changed. Sign in with it now.' } } })
      } catch (err) {
        if (err instanceof ResetLinkError) {
          setLinkDead(true)
          setKey('')
        }
        setError(shown(err, 'The password could not be changed. Try again.'))
      }
    })
  }

  const clearError = () => {
    if (error && !linkDead) setError(null)
  }

  return (
    <div className="mx-auto max-w-md space-y-6 py-8">
      <div className="space-y-1">
        <h1 className="flex items-center gap-2 text-2xl font-bold text-ink">
          <KeyRound className="size-6 text-action" aria-hidden="true" />
          Choose a new password
        </h1>
        <p className="text-sm text-ink-soft">You will sign in with it next, along with your authenticator app or passkey.</p>
      </div>

      <form onSubmit={submit} noValidate aria-busy={busy} className="space-y-4 rounded-xl border border-line bg-surface p-6">
        {linkDead && !error && <Alert>{RESET_REFUSED}</Alert>}
        {error && <Alert>{error}</Alert>}
        <PasswordInput
          label={`New password (${MIN_PASSWORD_LENGTH}+ characters)`}
          autoComplete="new-password"
          minLength={MIN_PASSWORD_LENGTH}
          value={password}
          visible={showPasswords}
          onToggleVisible={() => setShowPasswords((v) => !v)}
          invalid={error !== null && passwordProblem(password) !== null}
          disabled={disabled}
          onChange={(v) => {
            setPassword(v)
            clearError()
          }}
        />
        <PasswordInput
          label="Confirm password"
          autoComplete="new-password"
          value={confirm}
          visible={showPasswords}
          onToggleVisible={() => setShowPasswords((v) => !v)}
          invalid={error !== null && password !== confirm}
          disabled={disabled}
          onChange={(v) => {
            setConfirm(v)
            clearError()
          }}
        />
        <Button type="submit" variant="primary" className="w-full justify-center" disabled={disabled}>
          {busy ? 'Changing password…' : 'Change password'}
        </Button>
        {linkDead && (
          <Link to={PASSWORD_FORGOTTEN_PATH} className="block text-center text-xs font-medium text-action hover:underline">
            Get a new link by email
          </Link>
        )}
        <Link to="/login" className="block text-center text-xs font-medium text-action hover:underline">
          Go to sign in
        </Link>
      </form>
    </div>
  )
}

export const RECOVERY_SAVED_CONFIRMATION = 'I have saved these single-use recovery codes in a secure offline location'

export function RecoveryCodesPanel({ codes, onDone }: { codes: readonly string[]; onDone: () => void }) {
  const ackId = useId()
  const [saved, setSaved] = useState(false)
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null)
  const downloads = useRef<RecoveryCodesDownload[]>([])

  useEffect(
    () => () => {
      for (const d of downloads.current) d.revoke()
      downloads.current = []
    },
    [],
  )

  const copy = async () => {
    try {
      await copyRecoveryCodes(codes)
      setMessage({ ok: true, text: 'Codes copied. Paste them somewhere safe and offline.' })
    } catch (err) {
      setMessage({ ok: false, text: shown(err, 'The codes could not be copied.') })
    }
  }

  const download = () => {
    try {
      downloads.current.push(downloadRecoveryCodes(codes))
      setMessage({ ok: true, text: 'Saved as a .txt file. Move it somewhere safe and offline.' })
    } catch {
      setMessage({ ok: false, text: 'The file could not be saved. Copy the codes instead.' })
    }
  }

  return (
    <section aria-labelledby={`${ackId}-title`} className="space-y-4 rounded-xl border border-warning/40 bg-surface p-4">
      <div>
        <h2 id={`${ackId}-title`} className="font-semibold text-ink">
          Your recovery codes
        </h2>
        <p className="text-sm text-ink-soft">
          Each code signs you in once if you lose your phone. They are shown only now, so save them before you leave this page.
          Any older codes no longer work.
        </p>
      </div>
      <ol className="grid grid-cols-2 gap-2 rounded-lg bg-surface-muted p-3 font-mono text-sm text-ink" aria-label="Recovery codes">
        {codes.map((c) => (
          <li key={c}>{c}</li>
        ))}
      </ol>
      <div className="flex flex-wrap gap-2">
        <Button type="button" onClick={() => void copy()}>
          <Copy className="size-4" aria-hidden="true" />
          Copy to clipboard
        </Button>
        <Button type="button" onClick={download}>
          <Download className="size-4" aria-hidden="true" />
          Download .txt
        </Button>
      </div>
      {message && (message.ok ? <Notice>{message.text}</Notice> : <Alert>{message.text}</Alert>)}
      <label htmlFor={ackId} className="flex items-start gap-2 text-sm text-ink">
        <input id={ackId} type="checkbox" className="mt-0.5" checked={saved} onChange={(e) => setSaved(e.target.checked)} />
        {RECOVERY_SAVED_CONFIRMATION}
      </label>
      <Button type="button" variant="primary" disabled={!saved} onClick={onDone}>
        Done
      </Button>
    </section>
  )
}

const groupedSecret = (secret: string) => secret.replace(/\s+/g, '').replace(/(.{4})/g, '$1 ').trim()

export function MfaSetupPage({ api = authApi }: Readonly<ApiProp>) {
  const user = useSignedInUser()
  const codeId = useId()
  const passkeyId = useId()
  const [totp, setTotp] = useState<TotpSetup | null>(null)
  const [code, setCode] = useState('')
  const [passkeyName, setPasskeyName] = useState('')
  const [notice, setNotice] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  // Codes live only in this state, never in the query cache, and go when confirmed or when the page closes
  const [codes, setCodes] = useState<string[] | null>(null)
  const { run, busy } = useSubmitLock()
  const ceremony = useCeremony()
  const stepUp = useStepUpGate('change how you sign in')
  const ifRefused = { askFirst: false }
  const { data: methods, refetch } = useQuery({ queryKey: ['sign-in-methods'], queryFn: () => api.getSignInMethods() })
  const hasApp = totp?.active || methods?.hasApp

  // Re-reading the account clears the enrolment flag and reloads every record, which remounts
  // this page, so it waits until any new recovery codes have been put away
  const finishEnrolment = () => {
    if (!user.mustEnrollMfa) return
    void api.refreshIdentity().catch(() => setError('Sign-in is set up, but your account could not be reloaded. Reload the page.'))
  }

  const act = (work: () => Promise<void>, fallback: string) =>
    run(async () => {
      setError(null)
      setNotice(null)
      try {
        await work()
        void refetch()
      } catch (err) {
        if (isAbort(err)) return
        if (!(err instanceof StepUpRequiredError)) setError(shown(err, fallback))
        throw err
      }
    })

  const startTotp = () => stepUp.requireStepUp(() => act(async () => setTotp(await api.getTotpSetup()), 'Authenticator setup could not be loaded.'), ifRefused)

  const activate = (e: FormEvent) => {
    e.preventDefault()
    if (mfaCodeProblem({ kind: 'totp', code })) return
    stepUp.requireStepUp(
      () =>
        act(async () => {
          await api.activateTotp(code)
          setCode('')
          setTotp({ active: true, secret: null, otpauthUrl: null })
          try {
            setCodes(await api.viewRecoveryCodes())
            setNotice('Authenticator app turned on.')
          } catch {
            setNotice('Authenticator app turned on. Create your recovery codes below.')
            finishEnrolment()
          }
        }, 'The authenticator app could not be turned on.').catch((err: unknown) => {
          setCode('')
          throw err
        }),
      ifRefused,
    )
  }

  const regenerate = () => stepUp.requireStepUp(() => act(async () => setCodes(await api.generateRecoveryCodes()), 'Recovery codes could not be created.'))

  const registerPasskey = (e: FormEvent) => {
    e.preventDefault()
    stepUp.requireStepUp(
      () =>
        act(async () => {
          const codesCreated = await api.registerPasskey(passkeyName, ceremony())
          setPasskeyName('')
          setNotice('Passkey saved. You can now sign in with it.')
          if (!codesCreated) {
            finishEnrolment()
            return
          }
          try {
            setCodes(await api.viewRecoveryCodes())
          } catch {
            setNotice('Passkey saved. Create your recovery codes below.')
            finishEnrolment()
          }
        }, 'The passkey could not be saved.'),
      ifRefused,
    )
  }

  if (codes) {
    return (
      <div className="mx-auto max-w-2xl space-y-6">
        <h1 className="text-2xl font-bold text-ink">Security and sign-in</h1>
        {notice && <Notice>{notice}</Notice>}
        <RecoveryCodesPanel
          codes={codes}
          onDone={() => {
            setCodes(null)
            setNotice('Recovery codes saved.')
            finishEnrolment()
          }}
        />
      </div>
    )
  }

  return (
    <div className="mx-auto max-w-2xl space-y-6" aria-busy={busy}>
      <div>
        <h1 className="text-2xl font-bold text-ink">Security and sign-in</h1>
        <p className="text-sm text-ink-soft">
          Signed in as <span className="font-medium text-ink">{user.name}</span> ({user.role}). Everyone signs in with a passkey or an
          authenticator app as well as a password.
        </p>
      </div>

      {notice && <Notice>{notice}</Notice>}
      {error && <Alert>{error}</Alert>}
      {user.requiresPasskey && (
        <Alert>Your access needs a passkey. An authenticator app alone is not enough: register a passkey below to finish setting up.</Alert>
      )}

      <div className="grid gap-4 md:grid-cols-2">
        {!user.requiresPasskey && (
          <section className="space-y-3 rounded-xl border border-line bg-surface p-4">
            <h2 className="flex items-center gap-2 font-semibold text-ink">
              <Smartphone className="size-4 text-action" aria-hidden="true" />
              Authenticator app
            </h2>
            {hasApp && (
              <p className="text-sm text-ink">
                Your authenticator app is on. Only an administrator can move it to another phone:{' '}
                <Link to="/mfa/recovery" className="font-medium text-action hover:underline">
                  how to ask
                </Link>
                .
              </p>
            )}
            {!totp && !hasApp && (
              <Button type="button" disabled={busy} onClick={startTotp}>
                Set up an authenticator app
              </Button>
            )}
            {totp && !totp.active && totp.secret && (
              <form noValidate className="space-y-3" onSubmit={activate}>
                <p className="text-sm text-ink-soft">Scan this code with your authenticator app, or type the setup key.</p>
                {totp.otpauthUrl?.startsWith('otpauth://') && (
                  <div className="flex justify-center rounded-lg bg-white p-2">
                    <QrCodeSvg value={totp.otpauthUrl} label="QR code to add BeneMS to your authenticator app" />
                  </div>
                )}
                <div className="rounded-lg bg-surface-muted p-3">
                  <p className={labelClass}>Setup key</p>
                  <p className="break-all font-mono text-sm tracking-wider text-ink">{groupedSecret(totp.secret)}</p>
                </div>
                <div className="space-y-1.5">
                  <label htmlFor={codeId} className={labelClass}>
                    Then enter the 6-digit code it shows
                  </label>
                  <input
                    id={codeId}
                    autoComplete="one-time-code"
                    inputMode="numeric"
                    spellCheck={false}
                    maxLength={6}
                    className={`${inputClass} font-mono tracking-widest`}
                    value={code}
                    disabled={busy}
                    onChange={(e) => setCode(e.target.value.replace(/\D/g, ''))}
                  />
                </div>
                <Button type="submit" variant="primary" disabled={busy || code.length !== 6}>
                  {busy ? 'Checking…' : 'Turn on'}
                </Button>
              </form>
            )}
          </section>
        )}

        <section className="space-y-3 rounded-xl border border-line bg-surface p-4">
          <h2 className="flex items-center gap-2 font-semibold text-ink">
            <KeyRound className="size-4 text-action" aria-hidden="true" />
            Passkeys
          </h2>
          <p className="text-sm text-ink-soft">
            Sign in with your fingerprint, face, device PIN or a security key. A passkey only works on this site, so it cannot be
            phished.
          </p>
          {methods && methods.passkeys.length > 0 && <p className="wrap-break-word text-sm text-ink">Registered: {methods.passkeys.join(', ')}</p>}
          <form noValidate className="space-y-3" onSubmit={registerPasskey}>
            <div className="space-y-1.5">
              <label htmlFor={passkeyId} className={labelClass}>
                Passkey name
              </label>
              <input id={passkeyId} maxLength={60} className={inputClass} value={passkeyName} disabled={busy} onChange={(e) => setPasskeyName(e.target.value)} placeholder="Work laptop" />
            </div>
            <Button type="submit" variant="primary" disabled={busy || !passkeyName.trim()}>
              Register a passkey
            </Button>
          </form>
        </section>

        <section className="space-y-3 rounded-xl border border-line bg-surface p-4">
          <h2 className="flex items-center gap-2 font-semibold text-ink">
            <LifeBuoy className="size-4 text-action" aria-hidden="true" />
            Recovery codes
          </h2>
          <p className="text-sm text-ink-soft">
            Recovery codes let you sign in once each if you lose your phone. Creating new ones stops your current codes working.
          </p>
          {typeof methods?.codesLeft === 'number' && <p className="text-sm text-ink">{methods.codesLeft === 1 ? '1 code is left.' : `${methods.codesLeft} codes are left.`}</p>}
          <Button type="button" disabled={busy} onClick={regenerate}>
            Create new recovery codes
          </Button>
        </section>
      </div>

      <div className="flex items-center justify-between rounded-xl border border-line bg-surface p-4 text-sm">
        <span className="text-ink-soft">Review or sign out your other devices.</span>
        <Link to="/sessions" className="font-medium text-action hover:underline">
          View active sessions
        </Link>
      </div>
      {stepUp.modal}
    </div>
  )
}

function RecoveryLockedOut() {
  return (
    <div className="mx-auto max-w-lg space-y-6 py-6">
      <h1 className="flex items-center gap-2 text-2xl font-bold text-ink">
        <ShieldAlert className="size-6 text-warning" aria-hidden="true" />
        Lost your authenticator app or passkey
      </h1>
      <div className="space-y-3 rounded-xl border border-line bg-surface p-6 text-sm text-ink">
        <p>Contact an administrator. For your safety, account recovery is never started from this page.</p>
        <p className="text-ink-soft">
          An administrator confirms who you are outside this app and opens a recovery request. A second administrator must approve it
          before your sign-in methods are reset.
        </p>
        <Link to="/login" className="inline-block font-medium text-action hover:underline">
          Return to sign in
        </Link>
      </div>
    </div>
  )
}

/** Administrators open recovery for someone else; a second administrator approves or rejects it. */
export function MfaRecoveryPage({ api = authApi }: Readonly<ApiProp>) {
  const user = useSignedInUser()
  if (!user.authenticated || !can(user, 'mfa.recover')) return <RecoveryLockedOut />
  return <MfaRecoveryAdmin api={api} memberId={user.memberId} accountId={user.accountId} />
}

function MfaRecoveryAdmin({ api, memberId, accountId }: { api: AuthApi; memberId: string; accountId: string }) {
  const queryClient = useQueryClient()
  const queryKey = ['mfa-recovery', memberId]
  const requests = useQuery({ queryKey, queryFn: () => api.listMfaRecoveryRequests() })
  const userId = useId()
  const reasonId = useId()
  const [target, setTarget] = useState('')
  const [reason, setReason] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const openKey = useIntentIdempotencyKey()
  const decideKeys = useKeyedIdempotency()
  const { run, busy } = useSubmitLock()
  const stepUp = useStepUpGate('change account recovery')

  const guarded = (work: () => Promise<void>, fallback: string) =>
    run(async () => {
      setError(null)
      try {
        await work()
      } catch (err) {
        if (!(err instanceof StepUpRequiredError)) setError(shown(err, fallback))
        throw err
      } finally {
        void queryClient.invalidateQueries({ queryKey })
      }
    })

  const openRequest = (e: FormEvent) => {
    e.preventDefault()
    const problem = (target.trim() ? null : 'Enter the account to recover.') ?? recoveryReasonProblem(reason)
    if (problem) {
      setError(problem)
      return
    }
    stepUp.requireStepUp(() =>
      guarded(async () => {
        await api.openMfaRecovery(target, reason, openKey.key)
        openKey.renew()
        setTarget('')
        setReason('')
        setNotice('Recovery request opened. A second administrator must approve it.')
      }, 'The recovery request could not be opened.'),
    )
  }

  const decide = (request: MfaRecoveryRequest, decision: 'approve' | 'reject') =>
    stepUp.requireStepUp(() =>
      guarded(async () => {
        const intent = `${request.id}:${decision}`
        await api.decideMfaRecovery(request.id, decision, decideKeys.keyFor(intent))
        decideKeys.done(intent)
        setNotice(decision === 'approve' ? 'Recovery approved.' : 'Recovery rejected.')
      }, 'The recovery request could not be updated.'),
    )

  return (
    <div className="mx-auto max-w-3xl space-y-6" aria-busy={busy}>
      <div className="space-y-1">
        <h1 className="flex items-center gap-2 text-2xl font-bold text-ink">
          <ShieldAlert className="size-6 text-warning" aria-hidden="true" />
          Account recovery
        </h1>
        <p className="text-sm text-ink-soft">
          Confirm the person&apos;s identity by phone or in person before opening a request. A different administrator must approve it.
        </p>
      </div>

      {notice && !error && <Notice>{notice}</Notice>}
      {error && <Alert>{error}</Alert>}

      <form onSubmit={openRequest} noValidate className="space-y-4 rounded-xl border border-line bg-surface p-6">
        <div className="space-y-1.5">
          <label htmlFor={userId} className={labelClass}>
            Account to recover (user ID)
          </label>
          <input id={userId} autoComplete="off" spellCheck={false} maxLength={64} className={inputClass} value={target} disabled={busy} onChange={(e) => { setTarget(e.target.value); openKey.renew() }} />
        </div>
        <div className="space-y-1.5">
          <label htmlFor={reasonId} className={labelClass}>
            Reason, and how you confirmed who they are
          </label>
          <input id={reasonId} maxLength={500} className={inputClass} value={reason} disabled={busy} onChange={(e) => { setReason(e.target.value); openKey.renew() }} />
        </div>
        <Button type="submit" variant="primary" disabled={busy || !target.trim() || !reason.trim()}>
          Open recovery request
        </Button>
      </form>

      {requests.isPending && <p className="text-sm text-ink-soft">Loading requests…</p>}
      {requests.isError && <Alert>{shown(requests.error, 'Recovery requests could not be loaded.')}</Alert>}
      {requests.data?.length === 0 && <p className="text-sm text-ink-soft">No recovery requests.</p>}
      {requests.data && requests.data.length > 0 && (
        <ul className="divide-y divide-line rounded-xl border border-line bg-surface">
          {requests.data.map((r) => {
            const own = r.requestedById !== '' && (r.requestedById === memberId || r.requestedById === accountId)
            return (
              <li key={r.id} className="flex flex-wrap items-center justify-between gap-3 px-5 py-4 text-sm">
                <div>
                  <p className="font-medium text-ink">
                    {r.userId} · <span className="capitalize">{r.status}</span>
                  </p>
                  <p className="text-xs text-ink-soft">
                    {r.reason}
                    {r.createdAt ? ` · opened ${formatDateTime(r.createdAt)}` : ''}
                  </p>
                </div>
                {r.status === 'pending' && !own && (
                  <div className="flex gap-2">
                    <Button size="sm" disabled={busy} onClick={() => decide(r, 'reject')}>
                      Reject
                    </Button>
                    <Button size="sm" variant="primary" disabled={busy} onClick={() => decide(r, 'approve')}>
                      Approve
                    </Button>
                  </div>
                )}
                {r.status === 'pending' && own && <span className="text-xs text-ink-soft">Waiting for another administrator</span>}
              </li>
            )
          })}
        </ul>
      )}
      {stepUp.modal}
    </div>
  )
}

type PendingRevoke = { kind: 'one'; session: ActiveSession } | { kind: 'others'; count: number }

const revokeMessage = (p: PendingRevoke) => {
  if (p.kind === 'others') return `This signs out ${p.count} other ${p.count === 1 ? 'device' : 'devices'}. Anyone using them must sign in again.`
  if (p.session.current) return 'This signs you out on this device.'
  return `This signs out ${p.session.device}. Anyone using it must sign in again.`
}

export function ActiveSessionsPage({ api = authApi }: Readonly<ApiProp>) {
  const user = useSignedInUser()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const queryKey = ['active-sessions', user.memberId]
  const sessions = useQuery({ queryKey, queryFn: () => api.listSessions() })
  const [notice, setNotice] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState<PendingRevoke | null>(null)
  const othersKey = useIntentIdempotencyKey()
  const { run, busy } = useSubmitLock()
  const others = sessions.data?.filter((s) => !s.current) ?? []

  const confirmRevoke = () =>
    void run(async () => {
      if (!pending) return
      setError(null)
      try {
        if (pending.kind === 'one' && pending.session.current) {
          setPending(null)
          await api.signOut().catch(() => markServerSignOutIncomplete())
          void navigate('/login', { replace: true })
          return
        }
        if (pending.kind === 'one') {
          await api.revokeSession(pending.session.id)
          setNotice('That device is signed out.')
        } else {
          const revoked = await api.revokeOtherSessions(othersKey.key)
          othersKey.renew()
          setNotice(revoked === 1 ? '1 other device is signed out.' : `${revoked} other devices are signed out.`)
        }
        setPending(null)
        void queryClient.invalidateQueries({ queryKey })
      } catch (err) {
        setError(shown(err, 'That could not be done. Try again.'))
        void queryClient.invalidateQueries({ queryKey })
      }
    })

  return (
    <div className="mx-auto max-w-2xl space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-bold text-ink">
            <ShieldCheck className="size-6 text-action" aria-hidden="true" />
            Active sessions
          </h1>
          <p className="text-sm text-ink-soft">Devices signed in as {user.name}. A role change signs out every device.</p>
        </div>
        <Button variant="danger" disabled={others.length === 0 || busy} onClick={() => setPending({ kind: 'others', count: others.length })}>
          Sign out other sessions
        </Button>
      </div>

      {notice && !error && <Notice>{notice}</Notice>}
      {error && <Alert>{error}</Alert>}
      {sessions.isPending && <p className="text-sm text-ink-soft">Loading sessions…</p>}
      {sessions.isError && <Alert>{shown(sessions.error, 'Your sessions could not be loaded. Try again shortly.')}</Alert>}

      {sessions.data && (
        <ul className="divide-y divide-line rounded-xl border border-line bg-surface">
          {sessions.data.map((s) => (
            <li key={s.id} className="flex items-center justify-between gap-4 px-5 py-4">
              <div className="flex min-w-0 items-center gap-3">
                <Laptop className="size-5 shrink-0 text-ink-soft" aria-hidden="true" />
                <div className="min-w-0">
                  <p className="truncate text-sm font-medium text-ink" title={s.device}>
                    {s.device}
                    {s.current && <span className="ml-2 rounded-full bg-success/10 px-2 py-0.5 text-xs font-medium text-success">This device</span>}
                    {s.privileged && <span className="ml-2 rounded-full bg-warning/10 px-2 py-0.5 text-xs font-medium text-warning">Privileged</span>}
                  </p>
                  <p className="text-xs text-ink-soft">
                    {s.lastSeenAt ? `Last active ${formatDateTime(s.lastSeenAt)}` : 'Last activity unknown'}
                    {s.expiresAt ? ` · ends ${formatDateTime(s.expiresAt)}` : ''}
                  </p>
                </div>
              </div>
              <Button size="sm" variant="danger" disabled={busy} aria-label={s.current ? 'Sign out this device' : `Sign out ${s.device}`} onClick={() => setPending({ kind: 'one', session: s })}>
                Sign out
              </Button>
            </li>
          ))}
        </ul>
      )}

      <Modal
        open={pending !== null}
        onClose={() => {
          if (!busy) setPending(null)
        }}
        title={pending?.kind === 'others' ? 'Sign out other sessions' : 'Sign out a session'}
        size="sm"
        footer={
          <div className="flex justify-end gap-2">
            <Button disabled={busy} onClick={() => setPending(null)}>
              Cancel
            </Button>
            <Button variant="danger" disabled={busy} onClick={confirmRevoke}>
              {busy ? 'Signing out…' : 'Sign out'}
            </Button>
          </div>
        }
      >
        {pending && <p className="text-sm text-ink">{revokeMessage(pending)}</p>}
      </Modal>
    </div>
  )
}
