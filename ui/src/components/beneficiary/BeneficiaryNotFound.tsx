import { Link } from 'react-router-dom'
import { ArrowLeft, SearchX } from 'lucide-react'
import { EmptyState } from '@/components/ui/EmptyState'

export function BeneficiaryNotFound({ id }: { id: string }) {
  return (
    <EmptyState
      icon={SearchX}
      title="Beneficiary not found"
      actions={
        <Link
          to="/beneficiaries"
          className="inline-flex items-center gap-1.5 text-sm font-semibold text-action hover:text-action-hover"
        >
          <ArrowLeft className="size-4" /> Back to Beneficiaries
        </Link>
      }
    >
      {id.trim() ? (
        <>
          No beneficiary has the ID <span className="break-all font-medium text-ink">{id.trim()}</span>. Check the ID or
          find the person in the list.
        </>
      ) : (
        'No beneficiary ID was provided. Find the person in the list.'
      )}
    </EmptyState>
  )
}
