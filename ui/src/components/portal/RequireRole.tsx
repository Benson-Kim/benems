import { Fragment, useEffect, type ReactNode } from 'react'
import { Navigate, useLocation } from 'react-router-dom'
import { isServerApiMode } from '@/lib/apiMode'
import { can, type Action } from '@/lib/permissions'
import { sessionIdentityKey, useSignedInUser } from '@/lib/session'
import type { DutyScope } from '@/lib/missionTypes'
import { currentLocationTarget, isPublicAuthPath, SECURITY_SETUP_PATH } from '@/lib/routeState'
import { authApi } from '@/lib/authApi'
import { AccessDenied } from '@/pages/AccessDenied'
import { useGrantExpiry } from './useGrantExpiry'

interface RequireRoleProps {
  /** Permitted role names; fails closed when empty. System Admin is allowed for any non-empty role set. */
  roles: readonly string[]
  /** Also requires a scope of this kind, for pages that only make sense within one. */
  requiredScope?: DutyScope['kind']
  /** Also requires this permission, for pages that exist only to perform it. */
  action?: Action
  children: ReactNode
}

/**
 * Route-level guard matching what the sidebar shows. It hides pages; the server still enforces
 * every rule on every request.
 */
export function RequireRole({ roles, requiredScope, action, children }: Readonly<RequireRoleProps>) {
  const user = useSignedInUser()
  const location = useLocation()
  const expired = useGrantExpiry(user.grantExpiresAt)

  // The earliest grant lapsing may leave others live; the page stays locked until the server says so
  useEffect(() => {
    if (expired && user.authenticated) void authApi.refreshIdentity().catch(() => undefined)
  }, [expired, user.authenticated, user.grantExpiresAt])

  // Nothing of the page, and none of its queries, may start before the session is known
  if (user.authStatus === 'loading') {
    return (
      <div role="status" aria-live="polite" className="p-6 text-sm text-ink-soft">
        Checking your session…
      </div>
    )
  }
  if (!user.authenticated) {
    // Never remember a sign-in page as the place to return to, or sign-in would loop
    const from = isPublicAuthPath(location.pathname) ? undefined : currentLocationTarget(location)
    return <Navigate to="/login" replace state={from ? { from } : undefined} />
  }
  if (expired) return <AccessDenied reason="grant-expired" />
  // The server refuses every record until then, so no page may look open
  if (isServerApiMode && user.mustEnrollMfa && location.pathname !== SECURITY_SETUP_PATH) return <Navigate to={SECURITY_SETUP_PATH} replace />
  const roleAllowed = roles.length > 0 && (user.role === 'System Admin' || roles.includes(user.role))
  if (!roleAllowed) return <AccessDenied reason="role-denied" />
  if (requiredScope && !user.scope.some((s) => s.kind === requiredScope)) return <AccessDenied reason="out-of-scope" />
  if (action && !can(user, action, { grantExpiresAt: user.grantExpiresAt })) return <AccessDenied reason="role-denied" />
  return <Fragment key={sessionIdentityKey(user)}>{children}</Fragment>
}
