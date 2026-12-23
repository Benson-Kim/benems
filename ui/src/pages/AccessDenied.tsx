import { Link } from 'react-router-dom'
import { ShieldOff } from 'lucide-react'
import { buttonClass } from '@/lib/buttonStyles'
import { canAccessSection } from '@/lib/permissions'
import { useSignedInUser } from '@/lib/session'
import { EmptyState } from '@/components/ui/EmptyState'

interface AccessDeniedProps {
  message?: string
}

export function AccessDenied({ message }: Readonly<AccessDeniedProps>) {
  const user = useSignedInUser()
  const canViewDashboard = canAccessSection(user, 'Dashboard')
  const homeHref =
    user.role === 'Graduate'
      ? '/my/surveys'
      : user.role === 'School representative'
        ? '/schools'
        : canViewDashboard
          ? '/'
          : '/login'
  const homeLabel =
    user.role === 'Graduate'
      ? 'Go to My portal'
      : user.role === 'School representative'
        ? 'Go to Schools'
        : canViewDashboard
          ? 'Go to Dashboard'
          : 'Go to Sign in'

  return (
    <EmptyState
      icon={ShieldOff}
      title="Access restricted"
      actions={
        <Link to={homeHref} className={buttonClass('primary')}>
          {homeLabel}
        </Link>
      }
    >
      {message ?? (
        <>
          Your current role (<span className="font-medium text-ink">{user.role}</span>) does not include access to this
          page. Ask an access administrator if you need a role grant or scope renewal.
        </>
      )}
    </EmptyState>
  )
}
