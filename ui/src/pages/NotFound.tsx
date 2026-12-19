import { Link, useLocation } from 'react-router-dom'
import { Compass } from 'lucide-react'
import { buttonClass } from '@/lib/buttonStyles'
import { EmptyState } from '@/components/ui/EmptyState'
import { findNavPage } from '@/lib/nav'

export function NotFound() {
  const { pathname } = useLocation()
  const match = findNavPage(pathname)

  return (
    <EmptyState
      icon={match?.section.icon ?? Compass}
      title={match ? `${match.page.label} is not built yet` : 'Page not found'}
      actions={
        <>
          <Link
            to="/"
            className={buttonClass('primary')}
          >
            Go to Dashboard
          </Link>
          <Link
            to="/beneficiaries"
            className={buttonClass()}
          >
            Beneficiaries
          </Link>
        </>
      }
    >
      {match ? (
        'This section is planned. Until it is ready, use the Dashboard or the Beneficiaries list.'
      ) : (
        <>
          There is no page at <span className="break-all font-medium text-ink">{pathname}</span>. Check the address or
          go back to the Dashboard.
        </>
      )}
    </EmptyState>
  )
}
