import { Fragment, type ReactNode } from 'react'
import { Navigate } from 'react-router-dom'
import { sessionIdentityKey, useSignedInUser } from '@/lib/session'
import { AccessDenied } from '@/pages/AccessDenied'

interface RequireRoleProps {
  /** Permitted role names; fails closed when empty. System Admin is allowed for any non-empty role set. */
  roles: readonly string[]
  children: ReactNode
}

/**
 * Route-level UX guard matching Sidebar portal visibility.
 * Authoritative access control is always enforced server-side by Django + PostgreSQL RLS.
 */
export function RequireRole({ roles, children }: Readonly<RequireRoleProps>) {
  const user = useSignedInUser()
  if (!user.authenticated) return <Navigate to="/login" replace />
  if (roles.length > 0 && (user.role === 'System Admin' || roles.includes(user.role))) {
    return <Fragment key={sessionIdentityKey(user)}>{children}</Fragment>
  }
  return <AccessDenied />
}
