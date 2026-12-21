import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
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
  formatMoney,
  linesOf,
  recordsOf,
  restoreLine,
  restoreRecord,
  spentOn,
  totalsOf,
  type BudgetLine,
  type CurrencyTotals,
  type Currency,
  type FinancialRecord,
} from '@/lib/eventBudgets'
import { Button } from '@/components/ui/Button'

type Editing = { kind: 'line'; line?: BudgetLine } | { kind: 'record'; record?: FinancialRecord } | null
type Pending = { id: string; name: string; run: (reason: string) => Promise<unknown> }

const remaining = (minor: number, currency: Currency) =>
  minor < 0 ? <span className="font-medium text-danger">Over by {formatMoney(-minor, currency)}</span> : formatMoney(minor, currency)

const totalColumns: Column<CurrencyTotals>[] = [
  { header: 'Currency', accessor: (t) => <span className="font-medium">{t.currency}</span>, sortValue: (t) => t.currency },
  { header: 'Planned', accessor: (t) => formatMoney(t.planned, t.currency), align: 'right', sortValue: (t) => t.planned },
  { header: 'Spent', accessor: (t) => formatMoney(t.spent, t.currency), align: 'right', sortValue: (t) => t.spent },
  { header: 'Remaining', accessor: (t) => remaining(t.planned - t.spent, t.currency), align: 'right', sortValue: (t) => t.planned - t.spent },
  { header: 'Income', accessor: (t) => formatMoney(t.income, t.currency), align: 'right', sortValue: (t) => t.income },
]

export function EventBudget({ eventId, readOnly }: { eventId: string; readOnly: boolean }) {
  const [archived, setArchived] = useState(false)
  const [editing, setEditing] = useState<Editing>(null)
  const [archiving, setArchiving] = useState<Pending | null>(null)
  const [deleting, setDeleting] = useState<Pending | null>(null)
  const { notice, setNotice, act } = useRecordAction('This budget changed since the page loaded. The page is now up to date, so try again.')
  const { data, isPending } = useQuery({
    queryKey: budgetKey(eventId),
    queryFn: async () => ({ lines: linesOf(eventId), records: recordsOf(eventId) }),
  })
  const lines = data?.lines ?? []
  const records = data?.records ?? []
  const shown = <T extends BudgetLine | FinancialRecord>(rows: readonly T[]) => rows.filter((r) => Boolean(r.archivedAt) === archived)
  const lineOf = (id: string | null) => lines.find((l) => l.id === id)
  const editable = !readOnly && !archived

  const actions = <T extends BudgetLine | FinancialRecord>(
    row: T,
    edit: () => void,
    archive: (reason: string) => Promise<unknown>,
    restore: () => Promise<unknown>,
    remove: () => Promise<unknown>,
  ) =>
    row.archivedAt ? (
      <span className="flex justify-end gap-1">
        <RowAction label="Restore" onClick={() => void act(restore, `${row.id} is restored.`)} />
        <RowAction label="Delete" danger onClick={() => setDeleting({ id: row.id, name: row.description, run: remove })} />
      </span>
    ) : (
      <span className="flex justify-end gap-1">
        <RowAction label="Edit" onClick={edit} />
        <RowAction label="Archive" onClick={() => setArchiving({ id: row.id, name: row.description, run: archive })} />
      </span>
    )

  const actionColumn = <T extends BudgetLine | FinancialRecord>(render: (row: T) => ReturnType<typeof actions>): Column<T>[] =>
    readOnly ? [] : [{ header: 'Actions', accessor: render, align: 'right' }]

  const reasonColumn = <T extends BudgetLine | FinancialRecord>(): Column<T>[] =>
    archived ? [{ header: 'Archive reason', accessor: (r) => r.archiveReason ?? unknown(), sortValue: (r) => r.archiveReason }] : []

  const lineColumns: Column<BudgetLine>[] = [
    { header: 'Budget line', accessor: (l) => named(l.description, label(l.category)), sortValue: (l) => l.description },
    { header: 'Planned', accessor: (l) => formatMoney(l.plannedMinor, l.currency), align: 'right', sortValue: (l) => l.plannedMinor },
    { header: 'Spent', accessor: (l) => formatMoney(spentOn(l, records), l.currency), align: 'right', sortValue: (l) => spentOn(l, records) },
    {
      header: 'Remaining',
      accessor: (l) => remaining(l.plannedMinor - spentOn(l, records), l.currency),
      align: 'right',
      sortValue: (l) => l.plannedMinor - spentOn(l, records),
    },
    ...reasonColumn<BudgetLine>(),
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
    { header: 'Date', accessor: (r) => date(r.occurredOn), sortValue: (r) => r.occurredOn },
    { header: 'Record', accessor: (r) => named(r.description, r.reference || 'No reference'), sortValue: (r) => r.description },
    { header: 'Kind', accessor: (r) => label(r.kind), sortValue: (r) => label(r.kind) },
    {
      header: 'Budget line',
      accessor: (r) => lineOf(r.lineId)?.description ?? unknown('Not charged to a line'),
      sortValue: (r) => lineOf(r.lineId)?.description,
    },
    { header: 'Paid to or received from', accessor: (r) => r.counterparty, sortValue: (r) => r.counterparty },
    { header: 'Amount', accessor: (r) => formatMoney(r.amountMinor, r.currency), align: 'right', sortValue: (r) => r.amountMinor },
    ...reasonColumn<FinancialRecord>(),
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
  const pagedLines = usePagedRows(shown(lines), 'budget lines', lineColumns)
  const pagedRecords = usePagedRows(
    shown(records).sort((a, b) => b.occurredOn.localeCompare(a.occurredOn)),
    'records',
    recordColumns,
  )

  const saved = (text: string) => () => {
    setEditing(null)
    setNotice({ tone: 'status', text })
  }

  return (
    <section aria-labelledby={`budget-${eventId}`} className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 id={`budget-${eventId}`} className="text-lg font-semibold text-ink">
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
      {isPending ? (
        <p className="text-sm text-ink-soft">Loading budget…</p>
      ) : (
        <div className="animate-content-in space-y-4">
          {!archived && totalsOf(lines, records).length > 0 && (
            <Table columns={totalColumns} rows={totalsOf(lines, records)} rowKey={(t) => t.currency} />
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
        onClose={() => setArchiving(null)}
        onConfirm={(p, reason) => void act(() => p.run(reason), `${p.id} is archived. Find it under Archived.`)}
      />
      <DeleteRecordModal
        record={deleting}
        onClose={() => setDeleting(null)}
        onConfirm={(p) => void act(() => p.run(''), `${p.id} is deleted.`)}
      />
    </section>
  )
}
