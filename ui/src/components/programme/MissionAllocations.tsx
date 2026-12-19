import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Plus } from 'lucide-react'
import { ActionNotice } from '@/components/ui/ActionNotice'
import { ArchiveRecordModal, DeleteRecordModal, ReasonModal, RecordsToggle, RowAction } from '@/components/ui/RecordActions'
import { Table, type Column } from '@/components/ui/Table'
import { usePagedRows } from '@/components/ui/usePagedRows'
import { useRecordAction } from '@/components/ui/useRecordAction'
import { AllocationPanel } from './AllocationPanel'
import { named, unknown } from './cells'
import { StatusPill } from '@/components/ui/StatusPill'
import { label, toneFor } from '@/lib/missions'
import { formatMoney } from '@/lib/eventBudgets'
import {
  allocationKey,
  allocationsOf,
  allocationTotals,
  approvalView,
  approveAllocation,
  archiveAllocation,
  deleteAllocation,
  recipientLabel,
  restoreAllocation,
  withdrawApproval,
  type AllocationTotals,
  type MissionAllocation,
} from '@/lib/missionAllocations'
import { Button } from '@/components/ui/Button'

type Pending = { id: string; name: string; run: (reason: string) => Promise<unknown> }

const totalColumns: Column<AllocationTotals>[] = [
  { header: 'Currency', accessor: (t) => <span className="font-medium">{t.currency}</span>, sortValue: (t) => t.currency },
  { header: 'Approved', accessor: (t) => formatMoney(t.approved, t.currency), align: 'right', sortValue: (t) => t.approved },
  {
    header: 'Awaiting approval',
    accessor: (t) => <span className="text-ink-soft">{formatMoney(t.awaiting, t.currency)}</span>,
    align: 'right',
    sortValue: (t) => t.awaiting,
  },
  {
    header: 'Students supported',
    accessor: (t) => <span className="tabular-nums">{t.students}</span>,
    align: 'right',
    sortValue: (t) => t.students,
  },
]

const approvalCell = (a: MissionAllocation) => {
  const view = approvalView(a)
  return (
    <span className="block space-y-1">
      <StatusPill label={label(view.code)} tone={toneFor(view.code)} />
      <span className="block text-xs text-ink-soft">{view.detail}</span>
    </span>
  )
}

export function MissionAllocations({ eventId, readOnly }: { eventId: string; readOnly: boolean }) {
  const [archived, setArchived] = useState(false)
  const [editing, setEditing] = useState<{ allocation?: MissionAllocation } | null>(null)
  const [archiving, setArchiving] = useState<Pending | null>(null)
  const [deleting, setDeleting] = useState<Pending | null>(null)
  const [withdrawing, setWithdrawing] = useState<Pending | null>(null)
  const { notice, setNotice, act } = useRecordAction('These allocations changed since the page loaded. The page is now up to date, so try again.')
  const { data, isPending } = useQuery({ queryKey: allocationKey(eventId), queryFn: async () => allocationsOf(eventId) })
  const rows = data ?? []
  const editable = !readOnly && !archived
  const totals = allocationTotals(rows)

  const actions = (a: MissionAllocation) =>
    a.archivedAt ? (
      <span className="flex justify-end gap-1">
        <RowAction label="Restore" onClick={() => void act(() => restoreAllocation(a), `${a.id} is restored as a draft. It counts in the totals once someone else approves it.`)} />
        <RowAction label="Delete" danger onClick={() => setDeleting({ id: a.id, name: a.description, run: () => deleteAllocation(a) })} />
      </span>
    ) : (
      <span className="flex justify-end gap-1">
        {approvalView(a).canApprove && <RowAction label="Approve" onClick={() => void act(() => approveAllocation(a), `${a.id} is approved and now counts in the totals.`)} />}
        {approvalView(a).canWithdraw && (
          <RowAction label="Send back" onClick={() => setWithdrawing({ id: a.id, name: a.description, run: (reason) => withdrawApproval(a, reason) })} />
        )}
        <RowAction label="Edit" onClick={() => setEditing({ allocation: a })} />
        <RowAction label="Archive" onClick={() => setArchiving({ id: a.id, name: a.description, run: (reason) => archiveAllocation(a, reason) })} />
      </span>
    )

  const columns: Column<MissionAllocation>[] = [
    {
      header: 'Allocated to',
      accessor: (a) => named(recipientLabel(a).name, recipientLabel(a).detail),
      sortValue: (a) => recipientLabel(a).name,
    },
    { header: 'Support', accessor: (a) => named(a.description, label(a.supportKind)), sortValue: (a) => a.description },
    { header: 'Amount', accessor: (a) => formatMoney(a.amountMinor, a.currency), align: 'right', sortValue: (a) => a.amountMinor },
    { header: 'Approval', accessor: approvalCell, sortValue: (a) => label(approvalView(a).code) },
    ...(archived
      ? [
          {
            header: 'Archive reason',
            accessor: (a: MissionAllocation) => a.archiveReason ?? unknown(),
            sortValue: (a: MissionAllocation) => a.archiveReason,
          },
        ]
      : []),
    ...(readOnly ? [] : [{ header: 'Actions', accessor: actions, align: 'right' as const }]),
  ]
  const paged = usePagedRows(rows.filter((a) => Boolean(a.archivedAt) === archived), 'allocations', columns)

  return (
    <section aria-labelledby={`allocations-${eventId}`} className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 id={`allocations-${eventId}`} className="text-lg font-semibold text-ink">
            Allocations
          </h2>
          <p className="text-sm text-ink-soft">
            Named allocations go to KH college students only. Mission-school children are counted under their school, never named.
          </p>
          <p className="text-sm text-ink-soft">
            Totals count approved allocations only. Whoever drafts or changes an allocation cannot approve it. KES and USD are totalled apart and never converted.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <RecordsToggle
            archived={archived}
            onChange={(value) => {
              setArchived(value)
              paged.firstPage()
            }}
          />
          {editable && (
            <Button onClick={() => setEditing({})}>
              <Plus className="size-4" aria-hidden="true" />
              Allocation
            </Button>
          )}
        </div>
      </div>
      {readOnly && <p className="text-sm text-ink-soft">This mission is archived, so its allocations cannot be changed until it is restored.</p>}
      <ActionNotice notice={notice} />
      {isPending ? (
        <p className="text-sm text-ink-soft">Loading allocations…</p>
      ) : (
        <div className="animate-content-in space-y-4">
          {!archived && totals.length > 0 && <Table columns={totalColumns} rows={totals} rowKey={(t) => t.currency} />}
          <Table
            columns={columns}
            rows={paged.rows}
            {...paged.sortProps}
            rowKey={(a) => a.id}
            emptyMessage={archived ? 'No archived allocations.' : 'No allocations yet.'}
          />
          {paged.pagination}
        </div>
      )}

      {editing && (
        <AllocationPanel
          key={editing.allocation?.id ?? 'new'}
          eventId={eventId}
          allocation={editing.allocation}
          onClose={() => setEditing(null)}
          onSaved={(saved) => {
            setEditing(null)
            setNotice({
              tone: 'status',
              text: saved.approval
                ? `${saved.id} is saved and stays approved.`
                : `${saved.id} is saved as a draft. It counts in the totals once someone else approves it.`,
            })
          }}
        />
      )}
      <ArchiveRecordModal
        record={archiving}
        onClose={() => setArchiving(null)}
        onConfirm={(p, reason) => void act(() => p.run(reason), `${p.id} is archived. Find it under Archived.`)}
      />
      <ReasonModal
        record={withdrawing}
        onClose={() => setWithdrawing(null)}
        onConfirm={(p, reason) => void act(() => p.run(reason), `${p.id} is sent back. Its amount moves from approved to awaiting approval until someone approves it again.`)}
        fieldId="withdraw-reason"
        title="Withdraw this approval?"
        confirmLabel="Send back"
        placeholder="Why is this approval being withdrawn?"
        explain={(p) => `${p.name} (${p.id}) goes back to awaiting approval and leaves the approved totals. The original drafter still cannot approve it.`}
      />
      <DeleteRecordModal
        record={deleting}
        onClose={() => setDeleting(null)}
        onConfirm={(p) => void act(() => p.run(''), `${p.id} is deleted.`)}
      />
    </section>
  )
}
