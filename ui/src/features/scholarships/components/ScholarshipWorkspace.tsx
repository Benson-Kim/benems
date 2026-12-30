import { lazy, Suspense, useState } from 'react'
import { Button } from '@/components/ui/Button'
import { isServerApiMode } from '@/lib/apiMode'
import { can } from '@/lib/permissions'
import { useSignedInUser } from '@/lib/session'
import { emptyList } from '@/lib/records/emptyList'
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

// Loaded apart from the feature, which a graduate's pages share: how applications are scored never reaches a graduate.
const CycleRulesPanel = lazy(() => import('./CycleRulesPanel').then((panel) => ({ default: panel.CycleRulesPanel })))
const ShortlistPanel = lazy(() => import('./ShortlistPanel').then((panel) => ({ default: panel.ShortlistPanel })))
const ContestsPanel = lazy(() => import('./ContestsPanel').then((panel) => ({ default: panel.ContestsPanel })))

type Panel = { kind: 'cycles' | 'shortlist' | 'contests' } | { kind: 'rules'; cycleId: string }

export function ScholarshipWorkspace() {
  const user = useSignedInUser()
  const summary = useScholarshipSummary()
  const { cycles } = useScholarshipCycles()
  const { filters, setFilters, list, rows } = useScholarshipApplications()
  const [reviewing, setReviewing] = useState<{ id: string; title: string; subtitle: string } | null>(null)
  const [panel, setPanel] = useState<Panel | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  const closePanel = () => setPanel(null)
  const ruled = panel?.kind === 'rules' ? cycles.find((cycle) => cycle.id === panel.cycleId) : undefined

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
        <div className="flex flex-wrap gap-2">
          {isServerApiMode && <Button onClick={() => setPanel({ kind: 'shortlist' })}>Shortlist</Button>}
          {isServerApiMode && can(user, 'scholarship.reconsider', { grantExpiresAt: user.grantExpiresAt }) && (
            <Button onClick={() => setPanel({ kind: 'contests' })}>Requests to look again</Button>
          )}
          {can(user, 'scholarship.manage', { requiredScope: { kind: 'ORGANIZATION' }, grantExpiresAt: user.grantExpiresAt }) && (
            <Button onClick={() => setPanel({ kind: 'cycles' })}>Manage cycles</Button>
          )}
        </div>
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
          <ApplicationTable rows={rows} loading={list.isPending} emptyMessage={emptyList('applications', filters)} sort={filters.sort} onSort={(sort) => setFilters({ sort })} onOpen={open} />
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
      {panel?.kind === 'cycles' && <CycleManagementPanel onClose={closePanel} onRules={(cycleId) => setPanel({ kind: 'rules', cycleId })} />}
      <Suspense fallback={null}>
        {ruled && <CycleRulesPanel key={ruled.id} cycle={ruled} onClose={closePanel} />}
        {panel?.kind === 'shortlist' && <ShortlistPanel cycles={cycles} onClose={closePanel} />}
        {panel?.kind === 'contests' && <ContestsPanel onClose={closePanel} />}
      </Suspense>
    </div>
  )
}
