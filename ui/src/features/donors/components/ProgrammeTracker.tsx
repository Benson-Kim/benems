import type { ReactNode } from 'react'
import { Check, Circle } from 'lucide-react'
import { Card } from '@/components/records/layout'
import { formatDate } from '@/lib/dates'
import { formatMoney } from '@/lib/money'
import type { FundedProgramme, Milestone } from '../api/types'

function MilestoneRow({ milestone, children }: Readonly<{ milestone: Milestone; children?: ReactNode }>) {
  const { title, summary, due_on, reached_on } = milestone
  const Icon = reached_on ? Check : Circle
  return (
    <li className="flex items-start gap-2.5">
      <Icon className={`mt-0.5 size-4 shrink-0 ${reached_on ? 'text-success' : 'text-ink-soft'}`} aria-hidden="true" />
      <div className="min-w-0 flex-1">
        <p className="wrap-break-word text-sm text-ink">{title}</p>
        {summary && <p className="wrap-break-word text-xs text-ink-soft">{summary}</p>}
        <p className="text-xs text-ink-soft">{reached_on ? `Reached ${formatDate(reached_on)}` : due_on ? `Expected ${formatDate(due_on)}` : 'Not reached yet'}</p>
      </div>
      {children}
    </li>
  )
}

interface Props {
  programme: FundedProgramme
  actions?: ReactNode
  milestoneAction?: (milestone: Milestone) => ReactNode
}

export function ProgrammeTracker({ programme, actions, milestoneAction }: Readonly<Props>) {
  const { programme_public_title, currency, committed_minor, active_from, active_until, milestones } = programme
  return (
    <Card>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 className="wrap-break-word font-semibold text-ink">{programme_public_title}</h3>
          <p className="text-xs text-ink-soft">
            {formatMoney(committed_minor, currency)} committed, from {formatDate(active_from)}
            {active_until && ` to ${formatDate(active_until)}`}
          </p>
        </div>
        {actions}
      </div>
      {milestones.length === 0 ? (
        <p className="text-sm text-ink-soft">No milestones yet.</p>
      ) : (
        <ul className="space-y-2.5">
          {milestones.map((one) => (
            <MilestoneRow key={one.id} milestone={one}>
              {milestoneAction?.(one)}
            </MilestoneRow>
          ))}
        </ul>
      )}
    </Card>
  )
}
