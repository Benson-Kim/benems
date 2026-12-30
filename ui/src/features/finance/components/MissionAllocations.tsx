import { useId, useMemo, useState } from 'react'
import { Plus } from 'lucide-react'
import { named, stacked, unknown } from '@/components/programme/cells'
import { Button } from '@/components/ui/Button'
import { RecordsToggle } from '@/components/ui/RecordActions'
import { StatusPill } from '@/components/ui/StatusPill'
import { Table, type Column } from '@/components/ui/Table'
import { usePagedRows } from '@/components/ui/usePagedRows'
import { formatMoney } from '@/lib/money'
import type { Allocation } from '../api/types'
import { useAllocationMutations, useAllocations } from '../hooks/useAllocations'
import { useEventFinanceAccess } from '../hooks/useFinanceAccess'
import { wordsOf } from '../model/enums'
import { allocationTotals, type AllocationTotals } from '../model/totals'
import {
  allocationView,
  confirmApproveAllocation,
  confirmArchiveAllocation,
  confirmDeleteAllocation,
  confirmRestoreAllocation,
  confirmWithdrawApproval,
  recipientDetail,
} from '../model/viewModels'
import { AllocationForm } from './AllocationForm'
import { DisbursementDialog } from './DisbursementDialog'
import { EventNote } from './EventNote'
import { LoadFailure, Money, QuietNote } from './parts'
import { stepsColumn, type Step } from './stepsColumn'
import { useQuestion } from './useQuestion'

interface Props {
  eventId: string
  readOnly: boolean
}

const noAllocations: Allocation[] = []

const totalColumns: Column<AllocationTotals>[] = [
  { header: 'Currency', accessor: (t) => <span className="font-medium">{t.currency}</span>, sortValue: (t) => t.currency },
  { header: 'Awaiting approval', accessor: (t) => <Money minor={t.awaiting} currency={t.currency} />, align: 'right', sortValue: (t) => t.awaiting },
  { header: 'Approved, not paid', accessor: (t) => <Money minor={t.approved} currency={t.currency} />, align: 'right', sortValue: (t) => t.approved },
  { header: 'Paid', accessor: (t) => <Money minor={t.paid} currency={t.currency} />, align: 'right', sortValue: (t) => t.paid },
  { header: 'Students supported', accessor: (t) => <span className="tabular-nums">{t.students}</span>, align: 'right', sortValue: (t) => t.students },
]

export function MissionAllocations({ eventId, readOnly }: Readonly<Props>) {
  const access = useEventFinanceAccess(eventId)
  if (!access.canView) return <EventNote title="Allocations" keepsEvent={access.keepsEvent} />
  return <OpenAllocations eventId={eventId} readOnly={readOnly} />
}

function OpenAllocations({ eventId, readOnly }: Readonly<Props>) {
  const headingId = useId()
  const access = useEventFinanceAccess(eventId)
  const [archived, setArchived] = useState(false)
  const [editing, setEditing] = useState<{ id: string | null } | null>(null)
  const [paying, setPaying] = useState<Allocation | null>(null)
  const list = useAllocations(eventId, { archived, enabled: true })
  const mutations = useAllocationMutations(eventId)
  const question = useQuestion(mutations.form)
  const rows = list.data?.items ?? noAllocations
  const isPartial = list.data?.isPartial === true
  const totals = useMemo(() => allocationTotals(rows), [rows])

  const edit = (id: string | null) => () => {
    mutations.form.clear()
    question.say(null)
    setEditing({ id })
  }

  const stepsFor = (a: Allocation): (Step | false)[] => {
    if (readOnly) return []
    const { archive, approve, sendBack, restore, remove } = mutations
    const name = `“${a.description}”`
    if (archived) {
      return [
        access.canArchive && { label: 'Restore', run: question.ask(confirmRestoreAllocation(a), (_, saved) => restore(a, saved), `${name} is restored as a draft.`) },
        access.canDelete && { label: 'Delete', danger: true, run: question.ask(confirmDeleteAllocation(a), (_, saved) => remove(a, saved), `${name} is deleted.`) },
      ]
    }
    const { ownPart } = allocationView(a, access.personId)
    if (a.status === 'DRAFT') {
      return [
        access.canApprove && !ownPart && { label: 'Approve', run: question.ask(confirmApproveAllocation(a), (_, saved) => approve(a, saved), `${name} is approved and can now be paid.`) },
        access.canEdit && { label: 'Edit', run: edit(a.id) },
        access.canArchive && { label: 'Archive', run: question.ask(confirmArchiveAllocation(a), (reason, saved) => archive(a, reason, saved), `${name} is archived.`) },
      ]
    }
    if (a.status === 'APPROVED') {
      return [
        access.canPay &&
          !ownPart && {
            label: 'Pay',
            run: () => {
              mutations.form.clear()
              question.say(null)
              setPaying(a)
            },
          },
        access.canSendBack && {
          label: 'Send back',
          run: question.ask(confirmWithdrawApproval(a), (reason, saved) => sendBack(a, reason, saved), `${name} is a draft again.`),
        },
      ]
    }
    return []
  }

  const progress = (a: Allocation) => {
    const view = allocationView(a, access.personId)
    const mayStep = (a.status === 'DRAFT' && access.canApprove) || (a.status === 'APPROVED' && access.canPay)
    return (
      <span className="block space-y-1">
        <StatusPill label={view.badge.label} tone={view.badge.tone} />
        <span className="block text-xs text-ink-soft">{view.detail}</span>
        {mayStep && view.ownPart && !archived && <span className="block text-xs text-ink-soft">{view.ownPart}</span>}
      </span>
    )
  }

  const amount = (a: Allocation) => {
    const paid = <Money minor={a.amount_minor} currency={a.currency} />
    return a.refunded_minor > 0 ? stacked(paid, `${formatMoney(a.refunded_minor, a.currency)} came back`) : paid
  }

  const columns: Column<Allocation>[] = [
    { header: 'Allocated to', accessor: (a) => named(a.recipient.name, recipientDetail(a)), sortValue: (a) => a.recipient.name },
    { header: 'Support', accessor: (a) => named(a.description, wordsOf(a.support_kind)), sortValue: (a) => a.description },
    { header: 'Amount', accessor: amount, align: 'right', sortValue: (a) => a.amount_minor },
    { header: 'Progress', accessor: progress, sortValue: (a) => allocationView(a, access.personId).badge.label },
    ...(archived ? [{ header: 'Archive reason', accessor: (a: Allocation) => a.archive_reason || unknown(), sortValue: (a: Allocation) => a.archive_reason }] : []),
    ...stepsColumn(rows, stepsFor, mutations.form.busy),
  ]
  const paged = usePagedRows(rows, 'allocations', columns)

  return (
    <section aria-labelledby={headingId} className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 id={headingId} className="text-sm font-semibold text-ink">
            Allocations
          </h2>
          <QuietNote>Named allocations go to KH college students only. Mission-school children are counted under their school, never named.</QuietNote>
          <QuietNote>One person drafts, a second approves and a third pays. Each currency is totalled apart and never converted.</QuietNote>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <RecordsToggle
            archived={archived}
            onChange={(value) => {
              setArchived(value)
              paged.firstPage()
            }}
          />
          {access.canEdit && !readOnly && !archived && (
            <Button
              onClick={edit(null)}
            >
              <Plus className="size-4" aria-hidden="true" />
              Allocation
            </Button>
          )}
        </div>
      </div>
      {readOnly && <QuietNote>This mission is archived, so its allocations cannot be changed until it is restored.</QuietNote>}
      {question.note}
      {list.isPending && <QuietNote>Loading allocations…</QuietNote>}
      {list.isError && !list.data && (
        <LoadFailure message={list.error.message || 'The allocations could not be loaded.'} retry={() => list.refetch()} busy={list.isFetching} />
      )}
      {list.data && (
        <div className="animate-content-in space-y-4">
          {!archived && isPartial && <QuietNote>This mission has more allocations than this page can add up, so no totals are shown. An export has them all.</QuietNote>}
          {!archived && !isPartial && totals.length > 0 && <Table columns={totalColumns} rows={totals} rowKey={(t) => t.currency} />}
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
        <AllocationForm
          key={editing.id ?? 'new'}
          eventId={eventId}
          mutations={mutations}
          isNew={editing.id === null}
          latest={rows.find((a) => a.id === editing.id) ?? null}
          onClose={() => setEditing(null)}
          onSaved={() => {
            setEditing(null)
            question.say('The allocation is saved as a draft. Someone who did not draft it has to approve it.')
          }}
        />
      )}
      {paying && (
        <DisbursementDialog
          key={paying.id}
          allocation={paying}
          mutations={mutations}
          onClose={() => setPaying(null)}
          onPaid={() => {
            setPaying(null)
            question.say(`“${paying.description}” is paid.`)
          }}
        />
      )}
      {/* The open form shows the identity check itself, so only one copy of it is on the page. */}
      {editing === null && question.dialog}
    </section>
  )
}
