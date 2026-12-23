import { useId, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { Link, useLocation, useNavigate, useParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Copy, Download, Eye, EyeOff, KeyRound, Laptop, ShieldAlert, ShieldCheck, Smartphone, UserPlus } from 'lucide-react'
import { Button } from '@/components/ui/Button'
import { inputClass, labelClass } from '@/lib/formStyles'
import { useSignedInUser } from '@/lib/session'
import { UserFacingError } from '@/lib/errors'
import { formatDateTime } from '@/lib/dates'
import {
  authApi,
  emailProblem,
  InvitationError,
  isWellFormedInvitationToken,
  MIN_PASSWORD_LENGTH,
  mfaCodeProblem,
  passwordProblem,
  recoveryReasonProblem,
  type AuthApi,
  type MfaCodeKind,
  type MfaRecoveryStatus,
} from '@/lib/authApi'
import {
  acceptInvite,
  completeMfaSignIn,
  copyRecoveryCodes,
  downloadRecoveryCodes,
  safeInternalPath,
  signInWithPasskey,
  signInWithPassword,
  type FromState,
} from '@/lib/authFlows'
import { useStepUpGate } from '@/components/auth/useStepUpGate'
import { MfaCodeInput } from '@/components/auth/MfaCodeInput'

const shown = (err: unknown, fallback: string) => (err instanceof UserFacingError ? err.message : fallback)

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

interface PasswordInputProps {
  label: string
  value: string
  onChange: (value: string) => void
  autoComplete: string
  invalid: boolean
  disabled?: boolean
  minLength?: number
}

function PasswordInput({ label, value, onChange, autoComplete, invalid, disabled, minLength }: PasswordInputProps) {
  const id = useId()
  const [visible, setVisible] = useState(false)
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
          onClick={() => setVisible((v) => !v)}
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
  const destination = safeInternalPath((location.state as FromState | null)?.from)
  const emailId = useId()
  const [step, setStep] = useState<'credentials' | 'mfa'>('credentials')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [kind, setKind] = useState<MfaCodeKind>('totp')
  const [code, setCode] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)
  const inFlight = useRef(false)
  const queryClient = useQueryClient()

  const run = async (work: () => Promise<'mfa' | 'signed-in' | void>) => {
    if (inFlight.current) return
    inFlight.current = true
    setPending(true)
    setError(null)
    try {
      const outcome = await work()
      if (outcome === 'mfa') {
        setPassword('')
        setStep('mfa')
      } else {
        // On a shared computer the previous user's cached pages must never show for the new one
        queryClient.clear()
        void navigate(destination, { replace: true })
      }
    } catch (err) {
      setError(shown(err, 'Sign-in failed. Try again.'))
      setCode('')
    } finally {
      inFlight.current = false
      setPending(false)
    }
  }

  const submitCredentials = (e: FormEvent) => {
    e.preventDefault()
    const problem = emailProblem(email) ?? (password ? null : 'Enter your password.')
    if (problem) {
      setError(problem)
      return
    }
    void run(() => signInWithPassword(api, email, password))
  }

  const submitCode = (e: FormEvent) => {
    e.preventDefault()
    const problem = mfaCodeProblem({ kind, code })
    if (problem) {
      setError(problem)
      return
    }
    void run(() => completeMfaSignIn(api, { kind, code }))
  }

  return (
    <div className="mx-auto max-w-md space-y-6 py-8">
      <div className="space-y-1 text-center">
        <h1 className="text-2xl font-bold text-ink">Sign in to BeneMS</h1>
        <p className="text-sm text-ink-soft">Use your passkey, or your email and password with your authenticator app.</p>
      </div>

      {step === 'credentials' ? (
        <section className="space-y-4 rounded-xl border border-line bg-surface p-6">
          <Button type="button" variant="primary" className="w-full justify-center" disabled={pending} onClick={() => void run(() => signInWithPasskey(api))}>
            <KeyRound className="size-4" aria-hidden="true" />
            Sign in with a passkey
          </Button>

          <div className="relative text-center text-xs text-ink-soft">
            <span className="bg-surface px-2">or use your password and authenticator app</span>
          </div>

          <form onSubmit={submitCredentials} noValidate className="space-y-4">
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
                disabled={pending}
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
              invalid={error !== null && !password}
              disabled={pending}
              onChange={(v) => {
                setPassword(v)
                if (error) setError(null)
              }}
            />
            <Button type="submit" className="w-full justify-center" disabled={pending}>
              {pending ? 'Signing in…' : 'Continue'}
            </Button>
          </form>

          <div className="border-t border-line pt-3 text-xs">
            <Link to="/mfa/recovery" className="font-medium text-action hover:underline">
              Lost your MFA device?
            </Link>
          </div>
        </section>
      ) : (
        <form onSubmit={submitCode} noValidate className="space-y-4 rounded-xl border border-line bg-surface p-6">
          <h2 className="flex items-center gap-2 text-sm font-semibold text-ink">
            <Smartphone className="size-4 text-action" aria-hidden="true" />
            Second step
          </h2>
          {error && <Alert>{error}</Alert>}
          <MfaCodeInput
            kind={kind}
            value={code}
            invalid={error !== null}
            disabled={pending}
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
              disabled={pending}
              onClick={() => {
                setStep('credentials')
                setCode('')
                setError(null)
              }}
            >
              Back
            </Button>
            <Button type="submit" variant="primary" disabled={pending || !code.trim()}>
              {pending ? 'Checking…' : 'Verify and sign in'}
            </Button>
          </div>
        </form>
      )}
    </div>
  )
}

export function InviteAcceptPage({ api = authApi }: Readonly<ApiProp>) {
  const { token } = useParams<{ token: string }>()
  const normalizedToken = token?.trim() ?? ''
  const hasValidToken = isWellFormedInvitationToken(normalizedToken)
  return <InviteAcceptForm key={normalizedToken || 'missing'} token={hasValidToken ? normalizedToken : null} api={api} />
}

function InviteAcceptForm({ token, api }: { token: string | null; api: AuthApi }) {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [linkDead, setLinkDead] = useState(token === null)
  const [pending, setPending] = useState(false)
  const inFlight = useRef(false)
  const disabled = linkDead || pending

  const handleAccept = async (e: FormEvent) => {
    e.preventDefault()
    if (token === null || linkDead || inFlight.current) return
    const problem = passwordProblem(password) ?? (password === confirm ? null : 'The two passwords do not match.')
    if (problem) {
      setError(problem)
      return
    }
    inFlight.current = true
    setPending(true)
    setError(null)
    try {
      await acceptInvite(api, token, password, confirm)
      queryClient.clear()
      void navigate('/mfa/setup', { replace: true })
    } catch (err) {
      if (err instanceof InvitationError) setLinkDead(true)
      setError(shown(err, 'The invitation could not be accepted. Try again.'))
    } finally {
      inFlight.current = false
      setPending(false)
    }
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
        <p className="text-sm text-ink-soft">
          {token === null
            ? 'This invitation link is invalid or incomplete. Ask an administrator for a new invitation.'
            : 'Set a password for your account. Next you will set up your authenticator app or a passkey.'}
        </p>
      </div>

      <form onSubmit={(e) => void handleAccept(e)} noValidate className="space-y-4 rounded-xl border border-line bg-surface p-6">
        {error && <Alert>{error}</Alert>}
        <PasswordInput
          label={`New password (${MIN_PASSWORD_LENGTH}+ characters)`}
          autoComplete="new-password"
          minLength={MIN_PASSWORD_LENGTH}
          value={password}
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
          invalid={error !== null && password !== confirm}
          disabled={disabled}
          onChange={(v) => {
            setConfirm(v)
            clearError()
          }}
        />
        <Button type="submit" variant="primary" className="w-full justify-center" disabled={disabled}>
          {pending ? 'Setting password…' : 'Set password and continue'}
        </Button>
        {linkDead && token !== null && (
          <Link to="/login" className="block text-center text-xs font-medium text-action hover:underline">
            Go to sign in
          </Link>
        )}
      </form>
    </div>
  )
}

export function RecoveryCodesPanel({ codes, onDone }: { codes: readonly string[]; onDone: () => void }) {
  const ackId = useId()
  const [saved, setSaved] = useState(false)
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null)

  const copy = async () => {
    try {
      await copyRecoveryCodes(codes)
      setMessage({ ok: true, text: 'Codes copied. Paste them somewhere safe and offline.' })
    } catch (err) {
      setMessage({ ok: false, text: shown(err, 'The codes could not be copied.') })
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
        <Button
          type="button"
          onClick={() => {
            downloadRecoveryCodes(codes)
            setMessage({ ok: true, text: 'Saved as a .txt file. Move it somewhere safe and offline.' })
          }}
        >
          <Download className="size-4" aria-hidden="true" />
          Download .txt
        </Button>
      </div>
      {message && (message.ok ? <Notice>{message.text}</Notice> : <Alert>{message.text}</Alert>)}
      <label htmlFor={ackId} className="flex items-start gap-2 text-sm text-ink">
        <input id={ackId} type="checkbox" className="mt-0.5" checked={saved} onChange={(e) => setSaved(e.target.checked)} />
        I have saved these codes somewhere safe.
      </label>
      <Button type="button" variant="primary" disabled={!saved} onClick={onDone}>
        Done
      </Button>
    </section>
  )
}

export function MfaSetupPage({ api = authApi }: Readonly<ApiProp>) {
  const user = useSignedInUser()
  const codeId = useId()
  const passkeyId = useId()
  const [code, setCode] = useState('')
  const [passkeyName, setPasskeyName] = useState('')
  const [notice, setNotice] = useState<string | null>(null)
  const [codes, setCodes] = useState<string[] | null>(null)
  const setup = useQuery({ queryKey: ['totp-setup', user.memberId], queryFn: () => api.getTotpSetup() })

  const generate = useMutation({ mutationFn: () => api.generateRecoveryCodes(), onSuccess: setCodes })
  const activate = useMutation({
    mutationFn: async () => {
      await api.activateTotp(code)
      return api.generateRecoveryCodes()
    },
    onSuccess: (fresh) => {
      setCode('')
      setNotice('Authenticator app turned on.')
      setCodes(fresh)
    },
  })
  const passkey = useMutation({
    mutationFn: () => api.registerPasskey(passkeyName),
    onSuccess: () => {
      setPasskeyName('')
      setNotice('Passkey saved. You can now sign in with it.')
    },
  })
  const stepUp = useStepUpGate('replace your recovery codes')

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
          }}
        />
      </div>
    )
  }

  return (
    <div className="mx-auto max-w-2xl space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-ink">Security and sign-in</h1>
        <p className="text-sm text-ink-soft">
          Signed in as <span className="font-medium text-ink">{user.name}</span> ({user.role}). Staff with access to personal
          data sign in with a passkey or an authenticator app.
        </p>
      </div>

      {notice && <Notice>{notice}</Notice>}

      <div className="grid gap-4 md:grid-cols-2">
        <section className="space-y-3 rounded-xl border border-line bg-surface p-4">
          <h2 className="flex items-center gap-2 font-semibold text-ink">
            <Smartphone className="size-4 text-action" aria-hidden="true" />
            Authenticator app
          </h2>
          {setup.isPending && <p className="text-sm text-ink-soft">Loading…</p>}
          {setup.isError && <Alert>{shown(setup.error, 'Authenticator setup could not be loaded.')}</Alert>}
          {setup.data?.active && <p className="text-sm text-ink">Your authenticator app is on.</p>}
          {setup.data && !setup.data.active && setup.data.secret && (
            <form
              noValidate
              className="space-y-3"
              onSubmit={(e) => {
                e.preventDefault()
                if (!activate.isPending && !mfaCodeProblem({ kind: 'totp', code })) activate.mutate()
              }}
            >
              <p className="text-sm text-ink-soft">In your authenticator app, add an account with this setup key, or open the link on your phone.</p>
              <div className="rounded-lg bg-surface-muted p-3">
                <p className={labelClass}>Setup key</p>
                <p className="break-all font-mono text-sm tracking-wider text-ink">{setup.data.secret.replace(/(.{4})/g, '$1 ').trim()}</p>
                {setup.data.otpauthUrl?.startsWith('otpauth://') && (
                  <a href={setup.data.otpauthUrl} className="mt-2 inline-block text-xs font-medium text-action hover:underline">
                    Open in authenticator app
                  </a>
                )}
              </div>
              <div className="space-y-1.5">
                <label htmlFor={codeId} className={labelClass}>
                  Then enter the 6-digit code it shows
                </label>
                <input
                  id={codeId}
                  autoComplete="one-time-code"
                  inputMode="numeric"
                  maxLength={6}
                  aria-invalid={activate.isError}
                  className={`${inputClass} font-mono tracking-widest`}
                  value={code}
                  onChange={(e) => setCode(e.target.value.replace(/\D/g, ''))}
                />
              </div>
              {activate.isError && <Alert>{shown(activate.error, 'The authenticator app could not be turned on.')}</Alert>}
              <Button type="submit" variant="primary" disabled={activate.isPending || code.length !== 6}>
                {activate.isPending ? 'Checking…' : 'Turn on'}
              </Button>
            </form>
          )}
          <div className="space-y-2 border-t border-line pt-3">
            <p className="text-sm text-ink-soft">
              Recovery codes let you sign in once each if you lose your phone. Creating new ones stops your current codes working.
            </p>
            <Button disabled={generate.isPending} onClick={() => stepUp.requireStepUp(() => generate.mutate())}>
              Create new recovery codes
            </Button>
            {generate.isError && <Alert>{shown(generate.error, 'Recovery codes could not be created.')}</Alert>}
          </div>
        </section>

        <section className="space-y-3 rounded-xl border border-line bg-surface p-4">
          <h2 className="flex items-center gap-2 font-semibold text-ink">
            <KeyRound className="size-4 text-action" aria-hidden="true" />
            Passkeys
          </h2>
          <p className="text-sm text-ink-soft">
            Sign in with your fingerprint, face, device PIN or a security key. A passkey only works on this site, so it cannot be
            phished.
          </p>
          <form
            noValidate
            className="space-y-3"
            onSubmit={(e) => {
              e.preventDefault()
              if (!passkey.isPending) passkey.mutate()
            }}
          >
            <div className="space-y-1.5">
              <label htmlFor={passkeyId} className={labelClass}>
                Passkey name
              </label>
              <input
                id={passkeyId}
                maxLength={60}
                className={inputClass}
                value={passkeyName}
                onChange={(e) => setPasskeyName(e.target.value)}
                placeholder="Work laptop"
              />
            </div>
            {passkey.isError && <Alert>{shown(passkey.error, 'The passkey could not be saved.')}</Alert>}
            <Button type="submit" variant="primary" disabled={passkey.isPending || !passkeyName.trim()}>
              Register a passkey
            </Button>
          </form>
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

export function RecoveryStatus({ status }: { status: MfaRecoveryStatus }) {
  const stateText: Record<MfaRecoveryStatus['state'], string> = {
    awaiting_approval: `Waiting for officer approval: ${status.approvalsReceived} of ${status.approvalsRequired} received.`,
    cooling_off: status.coolingOffEndsAt
      ? `Approved. For your safety, the reset happens after ${formatDateTime(status.coolingOffEndsAt)}.`
      : `Approved. For your safety, the reset happens after a ${status.coolingOffHours}-hour wait.`,
    completed: 'Your MFA has been reset. Sign in and set up your authenticator app again.',
  }
  return (
    <div role="status" className="space-y-3 rounded-xl border border-line bg-surface p-6 text-sm text-ink">
      <p className="font-medium">Recovery request recorded.</p>
      <p className="text-ink-soft">
        If an account matches this email, {status.approvalsRequired} officers will each confirm who you are by phone or in person.
        After they approve, a {status.coolingOffHours}-hour wait starts and your registered contacts are told, before the reset takes
        effect.
      </p>
      <p>{stateText[status.state]}</p>
      <Link to="/login" className="inline-block font-medium text-action hover:underline">
        Return to sign in
      </Link>
    </div>
  )
}

export function MfaRecoveryPage({ api = authApi }: Readonly<ApiProp>) {
  const emailId = useId()
  const reasonId = useId()
  const [email, setEmail] = useState('')
  const [reason, setReason] = useState('')
  const [error, setError] = useState<string | null>(null)
  const recovery = useMutation({ mutationFn: () => api.requestMfaRecovery(email, reason) })

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault()
    if (recovery.isPending) return
    const problem = emailProblem(email) ?? recoveryReasonProblem(reason)
    if (problem) {
      setError(problem)
      return
    }
    setError(null)
    recovery.mutate()
  }

  return (
    <div className="mx-auto max-w-lg space-y-6 py-6">
      <div className="space-y-1">
        <h1 className="flex items-center gap-2 text-2xl font-bold text-ink">
          <ShieldAlert className="size-6 text-warning" aria-hidden="true" />
          Lost your MFA device
        </h1>
        <p className="text-sm text-ink-soft">
          Two officers confirm who you are outside this app, then a 24-hour wait applies before your sign-in methods are reset.
        </p>
      </div>

      {recovery.data ? (
        <RecoveryStatus status={recovery.data} />
      ) : (
        <form onSubmit={handleSubmit} noValidate className="space-y-4 rounded-xl border border-line bg-surface p-6">
          {(error || recovery.isError) && <Alert>{error ?? shown(recovery.error, 'The request could not be sent. Try again.')}</Alert>}
          <div className="space-y-1.5">
            <label htmlFor={emailId} className={labelClass}>
              Account email
            </label>
            <input
              id={emailId}
              type="email"
              autoComplete="email"
              autoCapitalize="none"
              spellCheck={false}
              maxLength={254}
              aria-invalid={error !== null && emailProblem(email) !== null}
              className={inputClass}
              value={email}
              onChange={(e) => {
                setEmail(e.target.value)
                if (error) setError(null)
              }}
              placeholder="name@kenyahelp.org"
            />
          </div>
          <div className="space-y-1.5">
            <label htmlFor={reasonId} className={labelClass}>
              What happened, and a phone number officers can call
            </label>
            <input
              id={reasonId}
              type="text"
              maxLength={500}
              aria-invalid={error !== null && recoveryReasonProblem(reason) !== null}
              className={inputClass}
              value={reason}
              onChange={(e) => {
                setReason(e.target.value)
                if (error) setError(null)
              }}
              placeholder="Lost phone; reachable on my registered number"
            />
          </div>
          <Button type="submit" variant="primary" disabled={recovery.isPending || !email.trim() || !reason.trim()}>
            {recovery.isPending ? 'Sending…' : 'Request recovery'}
          </Button>
        </form>
      )}
    </div>
  )
}

export function ActiveSessionsPage({ api = authApi }: Readonly<ApiProp>) {
  const user = useSignedInUser()
  const queryClient = useQueryClient()
  const queryKey = ['active-sessions', user.memberId]
  const sessions = useQuery({ queryKey, queryFn: () => api.listSessions() })
  const [notice, setNotice] = useState<string | null>(null)
  const [confirmingOthers, setConfirmingOthers] = useState(false)
  const refresh = () => queryClient.invalidateQueries({ queryKey })

  const revoke = useMutation({
    mutationFn: (id: string) => api.revokeSession(id),
    onSuccess: () => setNotice('That device is signed out.'),
    onSettled: refresh,
  })
  const revokeOthers = useMutation({
    mutationFn: () => api.revokeOtherSessions(),
    onSuccess: () => {
      setConfirmingOthers(false)
      setNotice('All your other devices are signed out.')
    },
    onSettled: refresh,
  })
  const others = sessions.data?.filter((s) => !s.current) ?? []
  const busy = revoke.isPending || revokeOthers.isPending
  const failure = revoke.error ?? revokeOthers.error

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
        {!confirmingOthers && (
          <Button variant="danger" disabled={others.length === 0 || busy} onClick={() => setConfirmingOthers(true)}>
            Sign out other sessions
          </Button>
        )}
      </div>

      {confirmingOthers && (
        <div
          role="alertdialog"
          aria-label="Sign out other sessions"
          className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-danger/40 bg-danger/5 p-4 text-sm"
        >
          <span className="text-ink">
            This signs out {others.length} other {others.length === 1 ? 'device' : 'devices'}. Anyone using them must sign in again.
          </span>
          <div className="flex gap-2">
            <Button size="sm" disabled={revokeOthers.isPending} onClick={() => setConfirmingOthers(false)}>
              Cancel
            </Button>
            <Button size="sm" variant="danger" disabled={revokeOthers.isPending} onClick={() => revokeOthers.mutate()}>
              {revokeOthers.isPending ? 'Signing out…' : 'Sign them out'}
            </Button>
          </div>
        </div>
      )}

      {notice && !failure && <Notice>{notice}</Notice>}
      {failure && <Alert>{shown(failure, 'That could not be done. Try again.')}</Alert>}
      {sessions.isPending && <p className="text-sm text-ink-soft">Loading sessions…</p>}
      {sessions.isError && <Alert>{shown(sessions.error, 'Your sessions could not be loaded. Try again shortly.')}</Alert>}

      {sessions.data && (
        <ul className="divide-y divide-line rounded-xl border border-line bg-surface">
          {sessions.data.map((s) => (
            <li key={s.id} className="flex items-center justify-between gap-4 px-5 py-4">
              <div className="flex items-center gap-3">
                <Laptop className="size-5 text-ink-soft" aria-hidden="true" />
                <div>
                  <p className="text-sm font-medium text-ink">
                    {s.device}{' '}
                    {s.current && <span className="ml-1 rounded-full bg-success/10 px-2 py-0.5 text-xs font-medium text-success">This device</span>}
                  </p>
                  <p className="text-xs text-ink-soft">
                    {s.location}
                    {s.lastActive ? ` · ${s.lastActive}` : ''}
                  </p>
                </div>
              </div>
              {!s.current && (
                <Button size="sm" variant="danger" disabled={busy} aria-label={`Sign out ${s.device}`} onClick={() => revoke.mutate(s.id)}>
                  Sign out
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
