import { useId, useState, type FormEvent } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { ShieldOff } from 'lucide-react'
import { buttonClass } from '@/lib/buttonStyles'
import { canAccessPage, canAccessSection } from '@/lib/permissions'
import { canSwitchAccess, useSignedInUser } from '@/lib/session'
import { EmptyState } from '@/components/ui/EmptyState'
import { Button } from '@/components/ui/Button'
import { TextArea } from '@/components/ui/TextArea'
import { labelClass } from '@/lib/formStyles'
import { UserFacingError } from '@/lib/errors'
import { authApi, type AuthApi } from '@/lib/authApi'
import { accessRequestFor, denialGuidance, parseDenialReason, type AccessDeniedReason, type DenialGuidance } from '@/lib/accessDenial'
import { readStateString } from '@/lib/routeState'
import { useIntentIdempotencyKey } from '@/lib/idempotency'
import { useSubmitLock } from '@/lib/useSubmitLock'

interface AccessDeniedProps {
  /** When absent, read from navigation state (`{ reason }`), falling back to a role refusal. */
  reason?: AccessDeniedReason
  /** Replaces the reason's standard explanation. */
  message?: string
  api?: Pick<AuthApi, 'requestAccess'>
}

function homeFor(role: string, canViewDashboard: boolean): { href: string; label: string } {
  if (role === 'Graduate') return { href: '/my/surveys', label: 'Go to My portal' }
  if (role === 'School representative') return { href: '/schools', label: 'Go to Schools' }
  if (canViewDashboard) return { href: '/', label: 'Go to Dashboard' }
  if (canAccessPage({ role }, 'Donor portal', '/donor')) return { href: '/donor', label: 'Go to your page' }
  if (canAccessPage({ role }, 'Committees', '/committees')) return { href: '/committees', label: 'Go to Committees' }
  return { href: '/login', label: 'Go to Sign in' }
}

function AccessRequestForm({ reason, guidance, api }: { reason: AccessDeniedReason; guidance: DenialGuidance; api: Pick<AuthApi, 'requestAccess'> }) {
  const id = useId()
  const location = useLocation()
  const queryClient = useQueryClient()
  const [why, setWhy] = useState('')
  const intent = useIntentIdempotencyKey()
  const request = useMutation({
    mutationFn: () => api.requestAccess(accessRequestFor(reason, why, location.pathname), intent.key),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['my-access-requests'] }),
  })
  const { run, busy } = useSubmitLock()

  if (request.data) {
    return (
      <p role="status" className="rounded-lg bg-success/10 px-3 py-2 text-sm text-success">
        Request {request.data.id} sent. An access administrator will review it and you will be told the outcome.
      </p>
    )
  }

  const submit = (e: FormEvent) => {
    e.preventDefault()
    void run(() => request.mutateAsync()).catch(() => undefined)
  }

  return (
    <form onSubmit={submit} noValidate className="space-y-2 text-left">
      <label htmlFor={id} className={labelClass}>
        Why you need it
      </label>
      <TextArea id={id} rows={2} maxLength={1000} value={why} onChange={(e) => { setWhy(e.target.value); intent.renew() }} placeholder="What you are working on and for how long" />
      {request.isError && (
        <p role="alert" className="text-sm text-danger">
          {request.error instanceof UserFacingError ? request.error.message : 'The request could not be sent. Try again.'}
        </p>
      )}
      <Button type="submit" size="sm" disabled={busy || why.trim().length === 0}>
        {busy ? 'Sending…' : guidance.requestLabel}
      </Button>
    </form>
  )
}

export function AccessDenied({ reason: given, message, api = authApi }: Readonly<AccessDeniedProps>) {
  const user = useSignedInUser()
  const location = useLocation()
  const reason = given ?? parseDenialReason(readStateString(location.state, 'reason')) ?? 'role-denied'
  const home = homeFor(user.role, canAccessSection(user, 'Dashboard'))
  const guidance = denialGuidance[reason]
  const askable = user.authenticated && guidance.requestable
  const footer = askable ? <AccessRequestForm key={reason} reason={reason} guidance={guidance} api={api} /> : undefined

  return (
    <EmptyState
      icon={ShieldOff}
      title={guidance.title}
      actions={
        <Link to={home.href} className={buttonClass('primary')}>
          {home.label}
        </Link>
      }
      footer={footer}
    >
      {message ??
        (reason === 'role-denied' && user.role ? (
          <>
            Your role (<span className="font-medium text-ink">{user.role}</span>) does not include this page. {guidance.body}
          </>
        ) : (
          guidance.body
        ))}
      {reason !== 'grant-expired' && canSwitchAccess(user) && ' You hold other access too: open your account menu and choose Switch access.'}
    </EmptyState>
  )
}
