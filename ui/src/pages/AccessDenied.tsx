import { useId, useState, type FormEvent } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { useMutation } from '@tanstack/react-query'
import { ShieldOff } from 'lucide-react'
import { buttonClass } from '@/lib/buttonStyles'
import { canAccessSection } from '@/lib/permissions'
import { useSignedInUser } from '@/lib/session'
import { EmptyState } from '@/components/ui/EmptyState'
import { Button } from '@/components/ui/Button'
import { TextArea } from '@/components/ui/TextArea'
import { labelClass } from '@/lib/formStyles'
import { UserFacingError } from '@/lib/errors'
import { authApi, type AuthApi } from '@/lib/authApi'
import { denialGuidance, type AccessDeniedReason, type DenialGuidance } from '@/lib/accessDenial'

interface AccessDeniedProps {
  reason?: AccessDeniedReason
  /** Replaces the reason's standard explanation. */
  message?: string
  api?: Pick<AuthApi, 'requestAccess'>
}

function homeFor(role: string, canViewDashboard: boolean): { href: string; label: string } {
  if (role === 'Graduate') return { href: '/my/surveys', label: 'Go to My portal' }
  if (role === 'School representative') return { href: '/schools', label: 'Go to Schools' }
  if (canViewDashboard) return { href: '/', label: 'Go to Dashboard' }
  return { href: '/login', label: 'Go to Sign in' }
}

function AccessRequestForm({ reason, guidance, api }: { reason: AccessDeniedReason; guidance: DenialGuidance; api: Pick<AuthApi, 'requestAccess'> }) {
  const id = useId()
  const location = useLocation()
  const [why, setWhy] = useState('')
  const request = useMutation({
    mutationFn: () => api.requestAccess({ kind: guidance.requestKind, reason: why, path: location.pathname, refusal: reason }),
  })

  if (request.data) {
    return (
      <p role="status" className="rounded-lg bg-success/10 px-3 py-2 text-sm text-success">
        Request {request.data.id} sent. An access administrator will review it and you will be told the outcome.
      </p>
    )
  }

  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (!request.isPending) request.mutate()
  }

  return (
    <form onSubmit={submit} noValidate className="space-y-2 text-left">
      <label htmlFor={id} className={labelClass}>
        Why you need it
      </label>
      <TextArea id={id} rows={2} maxLength={500} value={why} onChange={(e) => setWhy(e.target.value)} placeholder="What you are working on and for how long" />
      {request.isError && (
        <p role="alert" className="text-sm text-danger">
          {request.error instanceof UserFacingError ? request.error.message : 'The request could not be sent. Try again.'}
        </p>
      )}
      <Button type="submit" size="sm" disabled={request.isPending || why.trim().length === 0}>
        {request.isPending ? 'Sending…' : guidance.requestLabel}
      </Button>
    </form>
  )
}

export function AccessDenied({ reason = 'role-denied', message, api = authApi }: Readonly<AccessDeniedProps>) {
  const user = useSignedInUser()
  const home = homeFor(user.role, canAccessSection(user, 'Dashboard'))
  const guidance = denialGuidance[reason]

  return (
    <EmptyState
      icon={ShieldOff}
      title={guidance.title}
      actions={
        <Link to={home.href} className={buttonClass('primary')}>
          {home.label}
        </Link>
      }
      footer={user.authenticated && guidance.requestable ? <AccessRequestForm key={reason} reason={reason} guidance={guidance} api={api} /> : undefined}
    >
      {message ??
        (reason === 'role-denied' && user.role ? (
          <>
            Your role (<span className="font-medium text-ink">{user.role}</span>) does not include this page. {guidance.body}
          </>
        ) : (
          guidance.body
        ))}
    </EmptyState>
  )
}
