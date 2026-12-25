import { useState } from 'react'
import { stacked, unknown } from '@/components/programme/cells'
import { InfoPanel } from '@/components/ui/InfoPanel'
import { RowAction } from '@/components/ui/RecordActions'
import { Table, type Column } from '@/components/ui/Table'
import { formatDateTime } from '@/lib/dates'
import type { ApprovalStatus, Mission, MissionPlan, PlanDecision } from '../api/types'
import { useDecisions } from '../hooks/queries'
import { gateLabels, isClosed, label } from '../model/enums'
import { loadFailure, TRIP_WORDS } from '../model/errors'
import { CodePill, LoadFailure, LoadMore, SavedNote, SectionHeading } from './parts'
import { PlanApprovalDrawer } from './PlanApprovalDrawer'

const decisionColumns: Column<PlanDecision>[] = [
  { header: 'Decided', accessor: (d) => formatDateTime(d.decided_at) },
  { header: 'Approval', accessor: (d) => label(d.category) },
  { header: 'Decision', accessor: (d) => <CodePill code={d.outcome} /> },
  { header: 'Revision', align: 'right', accessor: (d) => d.programme_revision },
]

export function ApprovalsTab({ trip, plan }: Readonly<{ trip: Mission; plan: MissionPlan }>) {
  const { list, rows } = useDecisions(trip.id)
  const [note, setNote] = useState<string | null>(null)
  const [deciding, setDeciding] = useState<ApprovalStatus['category'] | null>(null)
  const status = plan.approvals.find((one) => one.category === deciding)
  const isOpen = !trip.archived_at && !isClosed(trip.phase)
  const columns: Column<ApprovalStatus>[] = [
    { header: 'Approval', accessor: (s) => <span className="font-medium">{label(s.category)}</span> },
    {
      header: `Revision ${trip.programme_revision}`,
      accessor: (s) => (s.current ? <CodePill code={s.current.outcome} /> : unknown('Not decided yet')),
    },
    {
      header: 'Earlier revision',
      accessor: (s) => (s.previous ? stacked(label(s.previous.outcome), `Revision ${s.previous.programme_revision}, ${formatDateTime(s.previous.decided_at)}`) : unknown('None')),
    },
    ...(isOpen && plan.approvals.some((one) => one.can_decide)
      ? [{ header: 'Actions', accessor: (s: ApprovalStatus) => s.can_decide && <RowAction label="Decide" onClick={() => setDeciding(s.category)} /> }]
      : []),
  ]

  return (
    <div className="space-y-6">
      <SavedNote message={note} />
      {plan.unmet.length > 0 && (
        <section aria-label="Still open" className="space-y-2">
          <SectionHeading title="Still open before the trip can be confirmed" />
          <ul className="list-disc space-y-1 pl-5 text-sm text-ink">
            {plan.unmet.map((gate) => (
              <li key={gate}>{gateLabels[gate]}</li>
            ))}
          </ul>
        </section>
      )}
      <Table columns={columns} rows={plan.approvals} rowKey={(s) => s.category} />
      <InfoPanel title="How readiness is worked out">
        <p>Only decisions about the plan as it stands count. A rejection blocks the trip, and any change to the plan needs new decisions. Finished tasks never count as an approval.</p>
      </InfoPanel>
      <section aria-label="Every decision" className="space-y-4">
        <SectionHeading title="Every decision" />
        {list.isError ? (
          <LoadFailure message={loadFailure(list.error, 'The decisions', TRIP_WORDS)} retry={list.refetch} busy={list.isFetching} />
        ) : (
          <>
            <Table columns={decisionColumns} rows={rows} rowKey={(d) => d.id} loading={list.isPending} emptyMessage="Nothing has been decided yet." />
            <LoadMore list={list} what="decisions" />
          </>
        )}
      </section>
      {status && (
        <PlanApprovalDrawer
          key={status.category}
          trip={trip}
          status={status}
          onClose={() => setDeciding(null)}
          onDecided={(decision) => {
            setDeciding(null)
            setNote(`${label(decision.category)} is ${label(decision.outcome).toLowerCase()} for revision ${decision.programme_revision}.`)
          }}
        />
      )}
    </div>
  )
}
