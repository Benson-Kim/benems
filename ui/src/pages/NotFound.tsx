import { Link, useLocation } from 'react-router-dom'
import { Compass } from 'lucide-react'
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
            className="rounded-lg bg-action px-4 py-2 text-sm font-medium text-white hover:bg-action-hover"
          >
            Go to Dashboard
          </Link>
          <Link
            to="/beneficiaries"
            className="rounded-lg border border-line bg-surface px-4 py-2 text-sm font-medium text-ink hover:bg-surface-muted"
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
