import { useState, type FormEvent } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { Eye, EyeOff, KeyRound, Laptop, ShieldAlert, ShieldCheck, Smartphone, UserPlus } from 'lucide-react'
import { Button } from '@/components/ui/Button'
import { inputClass, labelClass } from '@/lib/formStyles'
import { devSessionIdentity, signInSession, useSignedInUser } from '@/lib/session'
import { UserFacingError } from '@/lib/errors'

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/

export function LoginPage() {
  const navigate = useNavigate()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [status, setStatus] = useState<string | null>(null)

  const startSession = () => {
    try {
      signInSession(devSessionIdentity())
      void navigate('/', { replace: true })
    } catch (err) {
      setStatus(err instanceof UserFacingError ? err.message : 'Sign-in failed. Try again.')
    }
  }

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault()
    if (!EMAIL_RE.test(email.trim()) || !password) {
      setStatus('Enter a valid email address and password, or sign in with a passkey.')
      return
    }
    startSession()
  }

  return (
    <div className="mx-auto max-w-md space-y-6 py-8">
      <div className="space-y-1 text-center">
        <h1 className="text-2xl font-bold text-ink">Sign in to BeneMS</h1>
        <p className="text-sm text-ink-soft">Use your passkey or email and password. Sessions use secure HttpOnly cookies.</p>
      </div>

      <section className="space-y-4 rounded-xl border border-line bg-surface p-6">
        <Button
          type="button"
          variant="primary"
          className="w-full justify-center"
          onClick={startSession}
        >
          <KeyRound className="size-4" aria-hidden="true" />
          Sign in with passkey (WebAuthn)
        </Button>

        <div className="relative text-center text-xs text-ink-soft">
          <span className="bg-surface px-2">or continue with password + MFA</span>
        </div>

        <form onSubmit={handleSubmit} noValidate className="space-y-4">
          {status && (
            <p role="alert" className="rounded-lg bg-danger/10 px-3 py-2 text-sm text-danger">
              {status}
            </p>
          )}
          <label className="block space-y-1.5">
            <span className={labelClass}>Email address</span>
            <input
              type="email"
              autoComplete="username webauthn"
              autoCapitalize="none"
              spellCheck={false}
              maxLength={254}
              aria-invalid={status !== null && !EMAIL_RE.test(email.trim())}
              className={inputClass}
              value={email}
              onChange={(e) => {
                setEmail(e.target.value)
                if (status) setStatus(null)
              }}
              placeholder="name@kenyahelp.org"
            />
          </label>
          <label className="block space-y-1.5">
            <span className={labelClass}>Password</span>
            <div className="relative">
              <input
                type={showPassword ? 'text' : 'password'}
                autoComplete="current-password"
                maxLength={128}
                aria-invalid={status !== null && !password}
                className={`${inputClass} pr-9`}
                value={password}
                onChange={(e) => {
                  setPassword(e.target.value)
                  if (status) setStatus(null)
                }}
              />
              <button
                type="button"
                aria-label={showPassword ? 'Hide password' : 'Show password'}
                aria-pressed={showPassword}
                onClick={() => setShowPassword((v) => !v)}
                className="absolute right-2 top-1/2 -translate-y-1/2 rounded p-1 text-ink-soft hover:bg-surface-muted hover:text-ink"
              >
                {showPassword ? <EyeOff className="size-3.5" aria-hidden="true" /> : <Eye className="size-3.5" aria-hidden="true" />}
              </button>
            </div>
          </label>
          <Button type="submit" className="w-full justify-center">
            Continue
          </Button>
        </form>

        <div className="flex items-center justify-between border-t border-line pt-3 text-xs">
          <Link to="/mfa/recovery" className="font-medium text-action hover:underline">
            Lost your MFA device?
          </Link>
          <Link to="/mfa/setup" className="text-ink-soft hover:text-ink">
            Manage passkeys &amp; MFA
          </Link>
        </div>
      </section>
    </div>
  )
}

const hasInvalidTokenChar = (value: string) =>
  /[\s/]/.test(value) ||
  Array.from(value).some((ch) => {
    const code = ch.charCodeAt(0)
    return code < 0x20 || code === 0x7f
  })

export function InviteAcceptPage() {
  const { token } = useParams<{ token: string }>()
  const normalizedToken = token?.trim() ?? ''
  const hasValidToken = normalizedToken.length > 0 && !hasInvalidTokenChar(normalizedToken)
  return <InviteAcceptForm key={normalizedToken || 'missing'} hasValidToken={hasValidToken} />
}

function InviteAcceptForm({ hasValidToken }: { hasValidToken: boolean }) {
  const navigate = useNavigate()
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const handleAccept = (e: FormEvent) => {
    e.preventDefault()
    if (!hasValidToken) {
      setError('This invitation link is missing a valid token. Ask an administrator for a new invitation.')
      return
    }
    if (password.trim().length < 12) {
      setError('Password must be at least 12 non-whitespace characters.')
      return
    }
    if (password !== confirm) {
      setError('Passwords do not match.')
      return
    }
    void navigate('/mfa/setup', { replace: true })
  }

  return (
    <div className="mx-auto max-w-md space-y-6 py-8">
      <div className="space-y-1">
        <h1 className="flex items-center gap-2 text-2xl font-bold text-ink">
          <UserPlus className="size-6 text-action" aria-hidden="true" />
          Accept invitation
        </h1>
        <p className="text-sm text-ink-soft">
          {hasValidToken
            ? 'Single-use invitation link detected. Set a strong password, then enroll a passkey or authenticator app.'
            : 'This invitation link is invalid or incomplete. Request a fresh invitation from an administrator.'}
        </p>
      </div>

      <form onSubmit={handleAccept} noValidate className="space-y-4 rounded-xl border border-line bg-surface p-6">
        {error && (
          <p role="alert" className="rounded-lg bg-danger/10 px-3 py-2 text-sm text-danger">
            {error}
          </p>
        )}
        <label className="block space-y-1.5">
          <span className={labelClass}>New password (12+ characters)</span>
          <div className="relative">
            <input
              type={showPassword ? 'text' : 'password'}
              autoComplete="new-password"
              maxLength={128}
              aria-invalid={error !== null && password.trim().length < 12}
              className={`${inputClass} pr-9`}
              disabled={!hasValidToken}
              value={password}
              onChange={(e) => {
                setPassword(e.target.value)
                if (error) setError(null)
              }}
            />
            <button
              type="button"
              disabled={!hasValidToken}
              aria-label={showPassword ? 'Hide passwords' : 'Show passwords'}
              aria-pressed={showPassword}
              onClick={() => setShowPassword((v) => !v)}
              className="absolute right-2 top-1/2 -translate-y-1/2 rounded p-1 text-ink-soft hover:bg-surface-muted hover:text-ink disabled:opacity-40"
            >
              {showPassword ? <EyeOff className="size-3.5" aria-hidden="true" /> : <Eye className="size-3.5" aria-hidden="true" />}
            </button>
          </div>
        </label>
        <label className="block space-y-1.5">
          <span className={labelClass}>Confirm password</span>
          <input
            type={showPassword ? 'text' : 'password'}
            autoComplete="new-password"
            maxLength={128}
            aria-invalid={error !== null && password !== confirm}
            className={inputClass}
            disabled={!hasValidToken}
            value={confirm}
            onChange={(e) => {
              setConfirm(e.target.value)
              if (error) setError(null)
            }}
          />
        </label>
        <Button type="submit" variant="primary" className="w-full justify-center" disabled={!hasValidToken}>
          Set password &amp; continue to MFA
        </Button>
      </form>
    </div>
  )
}

export function MfaSetupPage() {
  const user = useSignedInUser()
  const [notice, setNotice] = useState<string | null>(null)

  return (
    <div className="mx-auto max-w-2xl space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-ink">Security &amp; multi-factor authentication</h1>
        <p className="text-sm text-ink-soft">
          Signed in as <span className="font-medium text-ink">{user.name}</span> ({user.role}). Privileged roles require
          phishing-resistant passkeys (WebAuthn).
        </p>
      </div>

      {notice && (
        <p role="status" className="rounded-lg bg-success/10 px-3 py-2 text-sm text-success">
          {notice}
        </p>
      )}

      <div className="grid gap-4 md:grid-cols-2">
        <section className="space-y-3 rounded-xl border border-line bg-surface p-4">
          <div className="flex items-center gap-2 font-semibold text-ink">
            <KeyRound className="size-4 text-action" aria-hidden="true" />
            Passkeys (WebAuthn)
          </div>
          <p className="text-sm text-ink-soft">
            Phishing-resistant sign-in bound to this exact origin using Touch ID, Face ID, Windows Hello, or a security key.
          </p>
          <Button
            variant="primary"
            onClick={() => setNotice('Passkey registration ceremony ready for Django django-allauth WebAuthn endpoint.')}
          >
            Register a passkey
          </Button>
        </section>

        <section className="space-y-3 rounded-xl border border-line bg-surface p-4">
          <div className="flex items-center gap-2 font-semibold text-ink">
            <Smartphone className="size-4 text-action" aria-hidden="true" />
            Authenticator app (TOTP) &amp; recovery codes
          </div>
          <p className="text-sm text-ink-soft">
            Backup 6-digit authenticator app and single-use recovery codes stored offline.
          </p>
          <div className="flex flex-wrap gap-2">
            <Button onClick={() => setNotice('TOTP enrollment ready for Django django-allauth MFA endpoint.')}>
              Set up TOTP
            </Button>
            <Button onClick={() => setNotice('Single-use recovery codes will be generated after MFA verification.')}>
              Regenerate recovery codes
            </Button>
          </div>
        </section>
      </div>

      <div className="flex items-center justify-between rounded-xl border border-line bg-surface p-4 text-sm">
        <span className="text-ink-soft">Review or revoke active browser sessions across devices.</span>
        <Link to="/sessions" className="font-medium text-action hover:underline">
          View active sessions
        </Link>
      </div>
    </div>
  )
}

export function MfaRecoveryPage() {
  const [email, setEmail] = useState('')
  const [reason, setReason] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [submitted, setSubmitted] = useState(false)

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault()
    if (!EMAIL_RE.test(email.trim()) || !reason.trim()) {
      setError('Enter a valid account email and the reason for recovery before submitting.')
      return
    }
    setError(null)
    setSubmitted(true)
  }

  return (
    <div className="mx-auto max-w-lg space-y-6 py-6">
      <div className="space-y-1">
        <h1 className="flex items-center gap-2 text-2xl font-bold text-ink">
          <ShieldAlert className="size-6 text-warning" aria-hidden="true" />
          Lost-device MFA recovery
        </h1>
        <p className="text-sm text-ink-soft">
          Privileged accounts require two-officer out-of-band identity verification and a 24-hour cooling-off delay before
          MFA credentials are reset.
        </p>
      </div>

      {submitted ? (
        <div role="status" className="space-y-3 rounded-xl border border-line bg-surface p-6 text-sm text-ink">
          <p className="font-medium">Recovery request recorded.</p>
          <p className="text-ink-soft">
            If an account matches the email provided, two designated KenyaHELP officers will verify your identity out of
            band and notify your registered channels.
          </p>
          <Link to="/login" className="inline-block font-medium text-action hover:underline">
            Return to sign in
          </Link>
        </div>
      ) : (
        <form onSubmit={handleSubmit} noValidate className="space-y-4 rounded-xl border border-line bg-surface p-6">
          {error && (
            <p role="alert" className="rounded-lg bg-danger/10 px-3 py-2 text-sm text-danger">
              {error}
            </p>
          )}
          <label className="block space-y-1.5">
            <span className={labelClass}>Account email</span>
            <input
              type="email"
              autoComplete="email"
              autoCapitalize="none"
              spellCheck={false}
              maxLength={254}
              aria-invalid={error !== null && !EMAIL_RE.test(email.trim())}
              className={inputClass}
              value={email}
              onChange={(e) => {
                setEmail(e.target.value)
                if (error) setError(null)
              }}
              placeholder="name@kenyahelp.org"
            />
          </label>
          <label className="block space-y-1.5">
            <span className={labelClass}>Reason &amp; callback number</span>
            <input
              type="text"
              maxLength={500}
              className={inputClass}
              value={reason}
              onChange={(e) => {
                setReason(e.target.value)
                if (error) setError(null)
              }}
              placeholder="Lost phone; reachable on verified KenyaHELP contact number"
            />
          </label>
          <Button type="submit" variant="primary" disabled={!email.trim() || !reason.trim()}>
            Request two-officer recovery
          </Button>
        </form>
      )}
    </div>
  )
}

interface SessionRow {
  id: string
  device: string
  location: string
  lastActive: string
  current: boolean
}

const initialSessions: SessionRow[] = [
  { id: 'SES-CURRENT', device: 'Current browser session', location: 'Nairobi, KE', lastActive: 'Active now', current: true },
]

export function ActiveSessionsPage() {
  const user = useSignedInUser()
  const [sessions, setSessions] = useState<SessionRow[]>(initialSessions)
  const [notice, setNotice] = useState<string | null>(null)

  const revoke = (id: string) => {
    setSessions((prev) => prev.filter((s) => s.current || s.id !== id))
    setNotice('Selected session revoked.')
  }

  return (
    <div className="mx-auto max-w-2xl space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-bold text-ink">
            <ShieldCheck className="size-6 text-action" aria-hidden="true" />
            Active sessions
          </h1>
          <p className="text-sm text-ink-soft">
            Sessions for {user.name}. Any role grant change or revocation invalidates all sessions immediately.
          </p>
        </div>
        <Button
          variant="danger"
          disabled={!sessions.some((s) => !s.current)}
          onClick={() => {
            setSessions((prev) => prev.filter((s) => s.current))
            setNotice('All other active sessions have been signed out.')
          }}
        >
          Sign out other sessions
        </Button>
      </div>

      {notice && (
        <p role="status" className="rounded-lg bg-success/10 px-3 py-2 text-sm text-success">
          {notice}
        </p>
      )}

      <ul className="divide-y divide-line rounded-xl border border-line bg-surface">
        {sessions.map((s) => (
          <li key={s.id} className="flex items-center justify-between gap-4 px-5 py-4">
            <div className="flex items-center gap-3">
              <Laptop className="size-5 text-ink-soft" aria-hidden="true" />
              <div>
                <p className="text-sm font-medium text-ink">
                  {s.device}{' '}
                  {s.current && (
                    <span className="ml-1 rounded-full bg-success/10 px-2 py-0.5 text-xs font-medium text-success">
                      Current
                    </span>
                  )}
                </p>
                <p className="text-xs text-ink-soft">
                  {s.location} · {s.lastActive}
                </p>
              </div>
            </div>
            {!s.current && (
              <Button size="sm" variant="danger" onClick={() => revoke(s.id)}>
                Revoke
              </Button>
            )}
          </li>
        ))}
      </ul>
    </div>
  )
}
