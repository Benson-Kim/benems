import { eventContext } from '@/lib/authContext'
import { useId, useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { can } from '@/lib/permissions'
import { useSignedInUser } from '@/lib/session'
import { Plus } from 'lucide-react'
import { ActionNotice } from '@/components/ui/ActionNotice'
import { ArchiveRecordModal, DeleteRecordModal, RecordsToggle, RowAction } from '@/components/ui/RecordActions'
import { Table, type Column } from '@/components/ui/Table'
import { usePagedRows } from '@/components/ui/usePagedRows'
import { useRecordAction } from '@/components/ui/useRecordAction'
import { BudgetLinePanel, FinancialRecordPanel } from './BudgetForms'
import { date, named, unknown } from './cells'
import { label } from '@/lib/missions'
import {
  archiveLine,
  archiveRecord,
  budgetKey,
  deleteLine,
  deleteRecord,
  fetchEventBudget,
  formatMoney,
  restoreLine,
  restoreRecord,
  totalsOf,
  type BudgetLine,
  type CurrencyTotals,
  type Currency,
  type FinancialRecord,
} from '@/lib/eventBudgets'
import { Button } from '@/components/ui/Button'

type Editing = { kind: 'line'; line?: BudgetLine } | { kind: 'record'; record?: FinancialRecord } | null
const emptyLines: BudgetLine[] = []
const emptyRecords: FinancialRecord[] = []

const lineBaseColumns: Column<BudgetLine>[] = [
  { header: 'Budget line', accessor: (l) => named(l.description, label(l.category)), sortValue: (l) => l.description },
  { header: 'Planned', accessor: (l) => moneyCell(l.plannedMinor, l.currency), align: 'right', sortValue: (l) => l.plannedMinor },
]
const archiveReasonLineColumn: Column<BudgetLine> = {
  header: 'Archive reason',
  accessor: (r) => r.archiveReason ?? unknown(),
  sortValue: (r) => r.archiveReason,
}
const recordLeadColumns: Column<FinancialRecord>[] = [
  { header: 'Date', accessor: (r) => date(r.occurredOn), sortValue: (r) => r.occurredOn },
  { header: 'Record', accessor: (r) => named(r.description, r.reference || 'No reference'), sortValue: (r) => r.description },
  { header: 'Kind', accessor: (r) => label(r.kind), sortValue: (r) => label(r.kind) },
]
const recordTailColumns: Column<FinancialRecord>[] = [
  { header: 'Paid to or received from', accessor: (r) => r.counterparty, sortValue: (r) => r.counterparty },
  { header: 'Amount', accessor: (r) => moneyCell(r.amountMinor, r.currency), align: 'right', sortValue: (r) => r.amountMinor },
]
const archiveReasonRecordColumn: Column<FinancialRecord> = {
  header: 'Archive reason',
  accessor: (r) => r.archiveReason ?? unknown(),
  sortValue: (r) => r.archiveReason,
}
type Pending = { id: string; name: string; run: (reason: string) => Promise<unknown> }

const moneyCell = (minor: number, currency: Currency) => <span className="tabular-nums">{formatMoney(minor, currency)}</span>

const remaining = (minor: number, currency: Currency) =>
  minor < 0 ? (
    <span className="font-medium text-danger tabular-nums">Over by {formatMoney(-minor, currency)}</span>
  ) : (
    moneyCell(minor, currency)
  )

const totalColumns: Column<CurrencyTotals>[] = [
  { header: 'Currency', accessor: (t) => <span className="font-medium">{t.currency}</span>, sortValue: (t) => t.currency },
  { header: 'Planned', accessor: (t) => moneyCell(t.planned, t.currency), align: 'right', sortValue: (t) => t.planned },
  { header: 'Spent', accessor: (t) => moneyCell(t.spent, t.currency), align: 'right', sortValue: (t) => t.spent },
  { header: 'Remaining', accessor: (t) => remaining(t.planned - t.spent, t.currency), align: 'right', sortValue: (t) => t.planned - t.spent },
  { header: 'Income', accessor: (t) => moneyCell(t.income, t.currency), align: 'right', sortValue: (t) => t.income },
]

export function EventBudget({ eventId, readOnly }: { eventId: string; readOnly: boolean }) {
  const headingId = useId()
  const user = useSignedInUser()
  const scope = eventContext(eventId)
  const canEditBudget = can(user, 'budget.edit', scope)
  const canDeleteBudget = can(user, 'budget.delete', scope)
  const [archived, setArchived] = useState(false)
  const [editing, setEditing] = useState<Editing>(null)
  const [archiving, setArchiving] = useState<Pending | null>(null)
  const [deleting, setDeleting] = useState<Pending | null>(null)
  const { notice, setNotice, act, busy } = useRecordAction('This budget changed since the page loaded. The page is now up to date, so try again.')
  const { data, isLoading, isError } = useQuery({
    queryKey: budgetKey(eventId),
    queryFn: () => fetchEventBudget(eventId),
    enabled: Boolean(eventId),
  })
  const lines = data?.lines ?? emptyLines
  const records = data?.records ?? emptyRecords
  const totals = useMemo(() => totalsOf(lines, records), [lines, records])
  const visibleLines = useMemo(() => lines.filter((r) => Boolean(r.archivedAt) === archived), [lines, archived])
  const visibleRecords = useMemo(
    () =>
      records
        .filter((r) => Boolean(r.archivedAt) === archived)
        .sort((a, b) => b.occurredOn.localeCompare(a.occurredOn)),
    [records, archived],
  )
  const spentLineColumns = useMemo<Column<BudgetLine>[]>(() => {
    const spentByKey = new Map<string, number>()
    for (const r of records) {
      if (r.archivedAt || r.kind !== 'EXPENSE' || !r.lineId) continue
      const key = `${r.lineId}\u0000${r.currency}`
      spentByKey.set(key, (spentByKey.get(key) ?? 0) + r.amountMinor)
    }
    const spentFor = (l: BudgetLine) => spentByKey.get(`${l.id}\u0000${l.currency}`) ?? 0
    return [
      { header: 'Spent', accessor: (l) => moneyCell(spentFor(l), l.currency), align: 'right', sortValue: spentFor },
      {
        header: 'Remaining',
        accessor: (l) => remaining(l.plannedMinor - spentFor(l), l.currency),
        align: 'right',
        sortValue: (l) => l.plannedMinor - spentFor(l),
      },
    ]
  }, [records])
  const recordLineColumn = useMemo<Column<FinancialRecord>>(() => {
    const lineById = new Map(lines.map((l) => [l.id, l.description]))
    return {
      header: 'Budget line',
      accessor: (r) => (r.lineId ? lineById.get(r.lineId) : undefined) ?? unknown('Not charged to a line'),
      sortValue: (r) => (r.lineId ? lineById.get(r.lineId) : undefined),
    }
  }, [lines])
  const editable = !readOnly && !archived && canEditBudget

  const actions = <T extends BudgetLine | FinancialRecord>(
    row: T,
    edit: () => void,
    archive: (reason: string) => Promise<unknown>,
    restore: () => Promise<unknown>,
    remove: () => Promise<unknown>,
  ) =>
    row.archivedAt ? (
      <span className="flex justify-end gap-1">
        {canEditBudget && <RowAction label="Restore" disabled={busy} onClick={() => void act(restore, `${row.id} is restored.`)} />}
        {canDeleteBudget && <RowAction label="Delete" danger disabled={busy} onClick={() => setDeleting({ id: row.id, name: row.description, run: remove })} />}
      </span>
    ) : (
      <span className="flex justify-end gap-1">
        {canEditBudget && <RowAction label="Edit" onClick={edit} />}
        {canEditBudget && <RowAction label="Archive" disabled={busy} onClick={() => setArchiving({ id: row.id, name: row.description, run: archive })} />}
      </span>
    )

  const actionColumn = <T extends BudgetLine | FinancialRecord>(render: (row: T) => ReturnType<typeof actions>): Column<T>[] =>
    readOnly || (archived ? !canEditBudget && !canDeleteBudget : !canEditBudget)
      ? []
      : [{ header: 'Actions', accessor: render, align: 'right' }]

  const lineColumns: Column<BudgetLine>[] = [
    ...lineBaseColumns,
    ...spentLineColumns,
    ...(archived ? [archiveReasonLineColumn] : []),
    ...actionColumn<BudgetLine>((l) =>
      actions(
        l,
        () => setEditing({ kind: 'line', line: l }),
        (reason) => archiveLine(l, reason),
        () => restoreLine(l),
        () => deleteLine(l),
      ),
    ),
  ]

  const recordColumns: Column<FinancialRecord>[] = [
    ...recordLeadColumns,
    recordLineColumn,
    ...recordTailColumns,
    ...(archived ? [archiveReasonRecordColumn] : []),
    ...actionColumn<FinancialRecord>((r) =>
      actions(
        r,
        () => setEditing({ kind: 'record', record: r }),
        (reason) => archiveRecord(r, reason),
        () => restoreRecord(r),
        () => deleteRecord(r),
      ),
    ),
  ]
  const pagedLines = usePagedRows(visibleLines, 'budget lines', lineColumns)
  const pagedRecords = usePagedRows(visibleRecords, 'records', recordColumns)

  const saved = (text: string) => () => {
    setEditing(null)
    setNotice({ tone: 'status', text })
  }

  return (
    <section aria-labelledby={headingId} className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 id={headingId} className="text-sm font-semibold text-ink">
            Budget and spending
          </h2>
          <p className="text-sm text-ink-soft">Totals are kept per currency and never added across currencies.</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <RecordsToggle
            archived={archived}
            onChange={(value) => {
              setArchived(value)
              pagedLines.firstPage()
              pagedRecords.firstPage()
            }}
          />
          {editable && (
            <>
              <Button onClick={() => setEditing({ kind: 'line' })}>
                <Plus className="size-4" aria-hidden="true" />
                Budget line
              </Button>
              <Button onClick={() => setEditing({ kind: 'record' })}>
                <Plus className="size-4" aria-hidden="true" />
                Payment or income
              </Button>
            </>
          )}
        </div>
      </div>
      {readOnly && <p className="text-sm text-ink-soft">This event is archived, so its budget cannot be changed until it is restored.</p>}
      <ActionNotice notice={notice} />
      {isError ? (
        <p role="alert" className="text-sm text-danger">Event budget could not be loaded. Try again shortly.</p>
      ) : isLoading ? (
        <p className="text-sm text-ink-soft">Loading budget…</p>
      ) : (
        <div className="animate-content-in space-y-4">
          {!archived && totals.length > 0 && (
            <Table columns={totalColumns} rows={totals} rowKey={(t) => t.currency} />
          )}
          <Table
            columns={lineColumns}
            rows={pagedLines.rows}
            {...pagedLines.sortProps}
            rowKey={(l) => l.id}
            emptyMessage={archived ? 'No archived budget lines.' : 'No budget lines yet.'}
          />
          {pagedLines.pagination}
          <Table
            columns={recordColumns}
            rows={pagedRecords.rows}
            {...pagedRecords.sortProps}
            rowKey={(r) => r.id}
            emptyMessage={archived ? 'No archived payments or income.' : 'No payments or income recorded yet.'}
          />
          {pagedRecords.pagination}
        </div>
      )}

      {editing?.kind === 'line' && (
        <BudgetLinePanel
          key={editing.line?.id ?? 'new'}
          eventId={eventId}
          line={editing.line}
          onClose={() => setEditing(null)}
          onSaved={saved('The budget line is saved.')}
        />
      )}
      {editing?.kind === 'record' && (
        <FinancialRecordPanel
          key={editing.record?.id ?? 'new'}
          eventId={eventId}
          lines={lines}
          record={editing.record}
          onClose={() => setEditing(null)}
          onSaved={saved('The record is saved.')}
        />
      )}
      <ArchiveRecordModal
        record={archiving}
        busy={busy}
        onClose={() => setArchiving(null)}
        refusal={notice?.tone === 'alert' ? notice.text : null}
        onConfirm={(p, reason) => act(() => p.run(reason), `${p.id} is archived. Find it under Archived.`)}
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
