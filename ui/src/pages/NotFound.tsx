import { Link, useLocation } from 'react-router-dom'
import { Compass } from 'lucide-react'
import { buttonClass } from '@/lib/buttonStyles'
import { EmptyState } from '@/components/ui/EmptyState'
import { findNavPage } from '@/lib/nav'
import { canAccessPage, canAccessSection } from '@/lib/permissions'
import { useSignedInUser } from '@/lib/session'

function displayPathname(pathname: string): string {
  try {
    return decodeURI(pathname)
  } catch {
    return pathname
  }
}

export function NotFound() {
  const { pathname } = useLocation()
  const readablePath = displayPathname(pathname)
  const user = useSignedInUser()
  const rawMatch = findNavPage(pathname)
  const match = rawMatch && canAccessPage(user, rawMatch.section.label, rawMatch.page.href) ? rawMatch : undefined
  const canViewDashboard = canAccessSection(user, 'Dashboard')
  const homeHref =
    user.role === 'Graduate'
      ? '/my/surveys'
      : user.role === 'School representative'
        ? '/schools'
        : canViewDashboard
          ? '/'
          : user.authenticated
            ? '/'
            : '/login'
  const homeDestination =
    user.role === 'Graduate'
      ? 'My portal'
      : user.role === 'School representative'
        ? 'Schools'
        : canViewDashboard
          ? 'the Dashboard'
          : user.authenticated
            ? 'your start page'
            : 'Sign in'
  const homeLabel = `Go to ${homeDestination === 'the Dashboard' ? 'Dashboard' : homeDestination}`
  const canViewBeneficiaries = canAccessSection(user, 'Beneficiaries')

  return (
    <EmptyState
      icon={match?.section.icon ?? Compass}
      title={match ? `${match.page.label} is not built yet` : 'Page not found'}
      actions={
        <>
          <Link
            to={homeHref}
            className={buttonClass('primary')}
          >
            {homeLabel}
          </Link>
          {canViewBeneficiaries && (
            <Link
              to="/beneficiaries"
              className={buttonClass()}
            >
              Beneficiaries
            </Link>
          )}
        </>
      }
    >
      {match ? (
        canViewBeneficiaries
          ? `This section is planned. Until it is ready, use ${homeDestination} or the Beneficiaries list.`
          : `This section is planned. Until it is ready, return to ${homeDestination}.`
      ) : (
        <>
          There is no page at <span className="break-all font-medium text-ink">{readablePath}</span>. Check the address or
          go back to {homeDestination}.
        </>
      )}
    </EmptyState>
  )
}
