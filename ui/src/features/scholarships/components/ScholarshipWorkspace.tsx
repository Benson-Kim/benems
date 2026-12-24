import { useState } from 'react'
import { Button } from '@/components/ui/Button'
import { can } from '@/lib/permissions'
import { useSignedInUser } from '@/lib/session'
import { useScholarshipApplications } from '../hooks/useScholarshipApplications'
import { useScholarshipCycles } from '../hooks/useScholarshipCycles'
import { useScholarshipSummary } from '../hooks/useScholarshipSummary'
import { failureOf } from '../model/errors'
import { ApplicationFiltersBar } from './ApplicationFiltersBar'
import { ApplicationReviewDrawer } from './ApplicationReviewDrawer'
import { ApplicationTable } from './ApplicationTable'
import { CycleManagementPanel } from './CycleManagementPanel'
import { LoadFailure, LoadMore } from './parts'
import { PolicyGateBanner } from './PolicyGateBanner'
import { SummaryStatsGrid } from './SummaryStatsGrid'

export function ScholarshipWorkspace() {
  const user = useSignedInUser()
  const summary = useScholarshipSummary()
  const { cycles } = useScholarshipCycles()
  const { filters, setFilters, list, rows } = useScholarshipApplications()
  const [reviewing, setReviewing] = useState<{ id: string; title: string; subtitle: string } | null>(null)
  const [isManagingCycles, setIsManagingCycles] = useState(false)
  const [notice, setNotice] = useState<string | null>(null)

  const open = (id: string) => {
    const row = rows.find((item) => item.id === id)
    if (!row) return
    setNotice(null)
    setReviewing({ id, title: `${row.graduate_name}, ${row.cycle_label}`, subtitle: row.reference_code })
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-ink">Scholarships</h1>
          <p className="text-sm text-ink-soft">Applications by cycle, their review state and the awards they led to.</p>
        </div>
        {can(user, 'scholarship.manage', { requiredScope: { kind: 'ORGANIZATION' }, grantExpiresAt: user.grantExpiresAt }) && (
          <Button onClick={() => setIsManagingCycles(true)}>Manage cycles</Button>
        )}
      </div>

      {notice && (
        <p role="status" className="rounded-lg bg-success/10 px-3 py-2 text-sm text-success">
          {notice}
        </p>
      )}
      {summary.isError && <LoadFailure message="Summary figures could not be loaded." retry={summary.refetch} busy={summary.isFetching} />}
      {summary.data && (
        <>
          <PolicyGateBanner decisionsEnabled={summary.data.decisions_enabled} />
          <SummaryStatsGrid summary={summary.data} />
        </>
      )}

      <ApplicationFiltersBar filters={filters} cycles={cycles} onChange={setFilters} />
      {list.isError ? (
        <LoadFailure
          message={failureOf(list.error, 'Applications could not be loaded. Try again shortly.').message}
          retry={list.refetch}
          busy={list.isFetching}
        />
      ) : (
        <div className="space-y-4">
          <ApplicationTable rows={rows} loading={list.isPending} sort={filters.sort} onSort={(sort) => setFilters({ sort })} onOpen={open} />
          <LoadMore list={list} what="applications" />
        </div>
      )}

      {reviewing && (
        <ApplicationReviewDrawer
          key={reviewing.id}
          {...reviewing}
          onClose={() => setReviewing(null)}
          onLeft={() => {
            setReviewing(null)
            setNotice('Your conflict of interest is recorded, and the application is no longer open to you.')
          }}
        />
      )}
      {isManagingCycles && <CycleManagementPanel onClose={() => setIsManagingCycles(false)} />}
    </div>
  )
}
