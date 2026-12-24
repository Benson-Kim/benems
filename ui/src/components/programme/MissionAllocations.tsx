import { eventContext } from '@/lib/authContext'
import { useId, useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { can } from '@/lib/permissions'
import { useSignedInUser } from '@/lib/session'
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
  allocationTotals,
  fetchMissionAllocations,
  maxWithdrawalReason,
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
const emptyAllocations: MissionAllocation[] = []
const allocationBaseColumns: Column<MissionAllocation>[] = [
  {
    header: 'Allocated to',
    accessor: (a) => named(recipientLabel(a).name, recipientLabel(a).detail),
    sortValue: (a) => recipientLabel(a).name,
  },
  { header: 'Support', accessor: (a) => named(a.description, label(a.supportKind)), sortValue: (a) => a.description },
  { header: 'Amount', accessor: (a) => <span className="tabular-nums">{formatMoney(a.amountMinor, a.currency)}</span>, align: 'right', sortValue: (a) => a.amountMinor },
]
const archiveReasonColumn: Column<MissionAllocation> = {
  header: 'Archive reason',
  accessor: (a) => a.archiveReason ?? unknown(),
  sortValue: (a) => a.archiveReason,
}

const totalColumns: Column<AllocationTotals>[] = [
  { header: 'Currency', accessor: (t) => <span className="font-medium">{t.currency}</span>, sortValue: (t) => t.currency },
  { header: 'Approved', accessor: (t) => <span className="tabular-nums">{formatMoney(t.approved, t.currency)}</span>, align: 'right', sortValue: (t) => t.approved },
  {
    header: 'Awaiting approval',
    accessor: (t) => <span className="text-ink-soft tabular-nums">{formatMoney(t.awaiting, t.currency)}</span>,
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

export function MissionAllocations({ eventId, readOnly }: { eventId: string; readOnly: boolean }) {
  const headingId = useId()
  const user = useSignedInUser()
  const scope = eventContext(eventId)
  const canApprove = can(user, 'allocation.approve', scope)
  const canWithdraw = can(user, 'allocation.withdrawApproval', scope)
  const canEdit = can(user, 'allocation.edit', scope)
  const canArchive = can(user, 'allocation.archive', scope)
  const canDelete = can(user, 'allocation.delete', scope)
  const [archived, setArchived] = useState(false)
  const [editing, setEditing] = useState<{ allocation?: MissionAllocation } | null>(null)
  const [archiving, setArchiving] = useState<Pending | null>(null)
  const [deleting, setDeleting] = useState<Pending | null>(null)
  const [withdrawing, setWithdrawing] = useState<Pending | null>(null)
  const { notice, setNotice, act, busy } = useRecordAction('These allocations changed since the page loaded. The page is now up to date, so try again.')
  const { data, isLoading, isError } = useQuery({
    queryKey: allocationKey(eventId),
    queryFn: () => fetchMissionAllocations(eventId),
    enabled: Boolean(eventId),
  })
  const refusal = notice?.tone === 'alert' ? notice.text : null
  const rows = data ?? emptyAllocations
  const editable = !readOnly && !archived && canEdit
  const hasActions = !readOnly && (archived ? canArchive || canDelete : canApprove || canWithdraw || canEdit || canArchive)
  const totals = useMemo(() => allocationTotals(rows), [rows])
  const visibleRows = useMemo(() => rows.filter((a) => Boolean(a.archivedAt) === archived), [rows, archived])

  const actions = (a: MissionAllocation) =>
    a.archivedAt ? (
      <span className="flex justify-end gap-1">
        {canArchive && <RowAction label="Restore" disabled={busy} onClick={() => void act(() => restoreAllocation(a), `${a.id} is restored as a draft. It counts in the totals once someone else approves it.`)} />}
        {canDelete && <RowAction label="Delete" danger disabled={busy} onClick={() => setDeleting({ id: a.id, name: a.description, run: () => deleteAllocation(a) })} />}
      </span>
    ) : (
      <span className="flex justify-end gap-1">
        {canApprove && approvalView(a, user).canApprove && <RowAction label="Approve" disabled={busy} onClick={() => void act(() => approveAllocation(a), `${a.id} is approved and now counts in the totals.`)} />}
        {canWithdraw && approvalView(a, user).canWithdraw && (
          <RowAction label="Send back" disabled={busy} onClick={() => setWithdrawing({ id: a.id, name: a.description, run: (reason) => withdrawApproval(a, reason) })} />
        )}
        {canEdit && <RowAction label="Edit" onClick={() => setEditing({ allocation: a })} />}
        {canArchive && <RowAction label="Archive" disabled={busy} onClick={() => setArchiving({ id: a.id, name: a.description, run: (reason) => archiveAllocation(a, reason) })} />}
      </span>
    )

  const approvalColumn = useMemo<Column<MissionAllocation>>(
    () => ({
      header: 'Approval',
      accessor: (a) => {
        const view = approvalView(a, user)
        return (
          <span className="block space-y-1">
            <StatusPill label={label(view.code)} tone={toneFor(view.code)} />
            <span className="block text-xs text-ink-soft">{view.detail}</span>
          </span>
        )
      },
      sortValue: (a) => label(approvalView(a, user).code),
    }),
    [user],
  )

  const columns: Column<MissionAllocation>[] = [
    ...allocationBaseColumns,
    approvalColumn,
    ...(archived ? [archiveReasonColumn] : []),
    ...(hasActions ? [{ header: 'Actions', accessor: actions, align: 'right' as const }] : []),
  ]
  const paged = usePagedRows(visibleRows, 'allocations', columns)

  return (
    <section aria-labelledby={headingId} className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 id={headingId} className="text-sm font-semibold text-ink">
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
      {isError ? (
        <p role="alert" className="text-sm text-danger">Allocations could not be loaded. Try again shortly.</p>
      ) : isLoading ? (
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
        busy={busy}
        onClose={() => setArchiving(null)}
        refusal={refusal}
        onConfirm={(p, reason) => act(() => p.run(reason), `${p.id} is archived. Find it under Archived.`)}
      />
      <ReasonModal
        record={withdrawing}
        busy={busy}
        onClose={() => setWithdrawing(null)}
        refusal={refusal}
        maxLength={maxWithdrawalReason}
        onConfirm={(p, reason) => act(() => p.run(reason), `${p.id} is sent back. Its amount moves from approved to awaiting approval until someone approves it again.`)}
        fieldId="withdraw-reason"
        title="Withdraw this approval?"
        confirmLabel="Send back"
        placeholder="Why is this approval being withdrawn?"
        explain={(p) => `${p.name} (${p.id}) goes back to awaiting approval and leaves the approved totals. The original drafter still cannot approve it.`}
      />
      <DeleteRecordModal
        record={deleting}
        busy={busy}
        onClose={() => setDeleting(null)}
        onConfirm={(p) => void act(() => p.run(''), `${p.id} is deleted.`)}
      />
    </section>
  )
}
