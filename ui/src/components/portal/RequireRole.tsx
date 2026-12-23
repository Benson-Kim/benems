import { Fragment, type ReactNode } from 'react'
import { Navigate, useLocation } from 'react-router-dom'
import { grantIsLive } from '@/lib/permissions'
import { sessionIdentityKey, useSignedInUser } from '@/lib/session'
import { safeInternalPath, type FromState } from '@/lib/authFlows'
import { AccessDenied } from '@/pages/AccessDenied'

interface RequireRoleProps {
  /** Permitted role names; fails closed when empty. System Admin is allowed for any non-empty role set. */
  roles: readonly string[]
  children: ReactNode
}

/**
 * Route-level UX guard matching Sidebar portal visibility.
 * Authoritative access control is always enforced by the server.
 */
export function RequireRole({ roles, children }: Readonly<RequireRoleProps>) {
  const user = useSignedInUser()
  const location = useLocation()
  if (!user.authenticated) {
    const state: FromState = { from: safeInternalPath(`${location.pathname}${location.search}`) }
    return <Navigate to="/login" replace state={state} />
  }
  if (!grantIsLive(user.grantExpiresAt)) return <AccessDenied reason="grant-expired" />
  if (roles.length > 0 && (user.role === 'System Admin' || roles.includes(user.role))) {
    return <Fragment key={sessionIdentityKey(user)}>{children}</Fragment>
  }
  return <AccessDenied reason="role-denied" />
}
