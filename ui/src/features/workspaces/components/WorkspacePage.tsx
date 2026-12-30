import { lazy, Suspense } from 'react'
import { Navigate, useLocation, useNavigate, useParams } from 'react-router-dom'
import { PageHeading } from '@/components/records/PageHeading'
import { LoadFailure } from '@/components/records/parts'
import { TabPanel, Tabs } from '@/components/ui/Tabs'
import type { OwnWorkspace } from '../api/types'
import { useSeat } from '../hooks/useSeat'
import { useWorkspaceCompartment } from '../hooks/useWorkspaceCompartment'
import { hrefOf } from '../model/choosing'
import { wordsOf } from '../model/words'
import { CollaborationsPage } from './CollaborationsPage'
import { CommitteeCharterPage } from './CommitteeCharterPage'
import { CommitteeRosterPage } from './CommitteeRosterPage'
import { MotionsAndVotesPage } from './MotionsAndVotesPage'
import { SchoolCoordinationCalendar } from './SchoolCoordinationCalendar'

const CommitteeBudgetWorkbench = lazy(() => import('@/features/finance').then((feature) => ({ default: feature.CommitteeBudgetWorkbench })))

const FIRST = 'charter'
const BACK = { to: '/committees', label: 'Committees' }

function OpenWorkspace({ workspace, page }: Readonly<{ workspace: OwnWorkspace; page: string }>) {
  const navigate = useNavigate()
  const seat = useSeat(workspace)
  const id = workspace.workspace_id
  const pages = [
    { value: FIRST, label: 'Charter', content: <CommitteeCharterPage workspaceId={id} canArchive={false} /> },
    { value: 'members', label: 'Members', content: <CommitteeRosterPage workspaceId={id} canAppoint={seat.canAppoint} canRemove={seat.canRemove} isAccessAdministrator={seat.canArchive} accountId={seat.accountId} /> },
    ...(seat.seesMotions ? [{ value: 'motions', label: 'Motions', content: <MotionsAndVotesPage workspace={workspace} /> }] : []),
    ...(seat.seesBudgets
      ? [
          {
            value: 'budgets',
            label: 'Budgets',
            content: (
              <Suspense fallback={<p className="text-sm text-ink-soft">Loading…</p>}>
                <CommitteeBudgetWorkbench workspaceId={id} office={workspace.office} isSafeguarding={workspace.is_safeguarding_compartment} canWrite={seat.takesPart} />
              </Suspense>
            ),
          },
        ]
      : []),
    ...(seat.seesSharing ? [{ value: 'sharing', label: 'Sharing', content: <CollaborationsPage workspace={workspace} /> }] : []),
    ...(seat.seesCalendar ? [{ value: 'calendar', label: 'School visits', content: <SchoolCoordinationCalendar workspaceId={seat.takesPart ? id : null} /> }] : []),
  ]
  const chosen = pages.find((one) => one.value === page)
  if (!chosen) return <Navigate to={hrefOf(workspace.slug)} replace />
  return (
    <div className="space-y-6">
      <PageHeading title={workspace.name} back={BACK}>
        {workspace.office && `You are its ${wordsOf(workspace.office).toLowerCase()}.`}
        {workspace.archived_at && ' This committee is closed, so its records can only be read.'}
      </PageHeading>
      <Tabs
        id="committee"
        aria-label="Committee pages"
        items={pages}
        value={chosen.value}
        onChange={(next) => navigate(hrefOf(workspace.slug, next === FIRST ? '' : next))}
      />
      <TabPanel items={pages} value={chosen.value} id="committee">
        {chosen.content}
      </TabPanel>
    </div>
  )
}

/** The address decides which committee this tab works in, over whatever the tab was using before. */
export function WorkspacePage() {
  const { workspaceSlug = '', page = FIRST } = useParams()
  const { state } = useLocation() as { state: { grantId?: string } | null }
  const compartment = useWorkspaceCompartment(workspaceSlug, state?.grantId ?? null)
  if (compartment.state === 'opening') return <p className="text-sm text-ink-soft">Opening the committee…</p>
  if (compartment.state === 'failed') {
    return (
      <div className="space-y-4">
        <PageHeading title="Committee" back={BACK} />
        <LoadFailure message={compartment.message} retry={compartment.retry} busy={false} />
      </div>
    )
  }
  if (compartment.state === 'closed') {
    return (
      <div className="space-y-4">
        <PageHeading title="Committee not found" back={BACK} />
        <p className="text-sm text-ink-soft">There is no committee here that you can open. Your seat may have ended.</p>
      </div>
    )
  }
  return <OpenWorkspace key={compartment.workspace.grant_id} workspace={compartment.workspace} page={page} />
}
