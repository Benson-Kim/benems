import { Button } from '@/components/ui/Button'
import { SidePanel } from '@/components/ui/SidePanel'
import { StatusPill } from '@/components/ui/StatusPill'
import { formatDate } from '@/lib/dates'
import type { PortalApplication, PortalAwardStep } from '../api/types'
import { useAwardHistory } from '../hooks/usePortalScholarships'
import { portalAwardActions, portalAwardStates } from '../model/enums'
import { awardAmount } from '../model/viewModels'
import { LoadFailure, LoadMore } from './parts'

export function AwardHistory({ steps, award }: Readonly<{ steps: readonly PortalAwardStep[]; award: PortalApplication['award'] }>) {
  if (!award || steps.length === 0) {
    return <p className="text-sm text-ink-soft">There is no award on this application yet. If one is made, every change to it is listed here, oldest first.</p>
  }
  return (
    <div className="space-y-3">
      <p className="text-sm text-ink">Amount: {awardAmount(award)}</p>
      {award.conditions && <p className="text-sm break-words whitespace-pre-wrap text-ink">Conditions: {award.conditions}</p>}
      <p className="text-sm text-ink-soft">Oldest first. Earlier entries are kept when the award changes.</p>
      <ol className="space-y-3">
        {steps.map((step) => (
          <li key={step.sequence} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-line px-3 py-2">
            <span className="flex items-center gap-2 text-sm text-ink">
              {portalAwardActions[step.action]}
              <StatusPill label={portalAwardStates[step.state].label} tone={portalAwardStates[step.state].tone} />
            </span>
            <span className="text-sm text-ink-soft">{formatDate(step.at)}</span>
          </li>
        ))}
      </ol>
    </div>
  )
}

function LoadedHistory({ application }: Readonly<{ application: PortalApplication }>) {
  const { list, steps } = useAwardHistory(application.id)
  if (list.isError) return <LoadFailure message="This award history could not be loaded. Try again shortly." retry={list.refetch} busy={list.isFetching} />
  if (list.isPending) return <p className="text-sm text-ink-soft">Loading…</p>
  return (
    <div className="space-y-3">
      <AwardHistory steps={steps} award={application.award} />
      <LoadMore list={list} what="changes" />
    </div>
  )
}

export function PortalAwardHistoryDrawer({ application, onClose }: Readonly<{ application: PortalApplication; onClose: () => void }>) {
  return (
    <SidePanel
      open
      onClose={onClose}
      title="Award history"
      subtitle={`${application.cycle_label}, ${application.course_label}`}
      footer={<Button onClick={onClose}>Close</Button>}
    >
      <LoadedHistory application={application} />
    </SidePanel>
  )
}
