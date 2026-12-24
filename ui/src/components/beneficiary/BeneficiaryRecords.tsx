import type { ReactNode } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useLocation, useSearchParams } from 'react-router-dom'
import { Button } from '@/components/ui/Button'
import { isServerApiMode } from '@/lib/apiMode'
import { beneficiaryStore } from '@/lib/beneficiaryList'
import { loadEducation } from '@/features/education/educationRecords'
import { errorText } from '@/lib/errors'
import { loadFamily } from '@/features/beneficiaries/familyRecords'
import { readStateString } from '@/lib/routeState'

type Part = 'family' | 'education'

const loaders: Readonly<Record<Part, (beneficiaryId: string, signal?: AbortSignal) => Promise<void>>> = { family: loadFamily, education: loadEducation }

async function load(part: Part, beneficiaryId: string, signal: AbortSignal) {
  // The record comes first: its school decides whether this person may see the rest
  if (await beneficiaryStore.refreshOne(beneficiaryId, signal)) await loaders[part](beneficiaryId, signal)
  return true
}

/** Loads a beneficiary's family or education from the server before the screens inside read them. */
export function BeneficiaryRecords({ part, beneficiaryId, children }: Readonly<{ part: Part; beneficiaryId: string; children: ReactNode }>) {
  const { data, isPending, isError, error, isFetching, refetch } = useQuery({
    queryKey: ['beneficiary-records', beneficiaryId, part],
    queryFn: ({ signal }) => load(part, beneficiaryId, signal),
    enabled: isServerApiMode && Boolean(beneficiaryId),
  })
  if (!isServerApiMode || !beneficiaryId) return children
  if (isPending) return <p role="status" className="text-sm text-ink-soft">Loading records…</p>
  const problem = isError && (
    <div role="alert" className="space-y-3">
      <p className="text-sm text-danger">{errorText(error, 'These records could not be loaded.')}</p>
      <Button size="sm" disabled={isFetching} onClick={() => void refetch()}>
        {isFetching ? 'Retrying…' : 'Try again'}
      </Button>
    </div>
  )
  // A form may be open inside, so a failed refresh is reported above it and never replaces it
  return (
    <>
      {problem}
      {data !== undefined && children}
    </>
  )
}

/** The same for a page whose address names the beneficiary. */
export function RoutedBeneficiaryRecords({ part, children }: Readonly<{ part: Part; children: ReactNode }>) {
  const [searchParams] = useSearchParams()
  const { state } = useLocation()
  const beneficiaryId = searchParams.get('beneficiary')?.trim() || readStateString(state, 'beneficiaryId') || ''
  return (
    <BeneficiaryRecords part={part} beneficiaryId={beneficiaryId}>
      {children}
    </BeneficiaryRecords>
  )
}
