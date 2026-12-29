import { useId, useMemo, useState } from 'react'
import { Plus } from 'lucide-react'
import { date, named, stacked, unknown } from '@/components/programme/cells'
import { Button } from '@/components/ui/Button'
import { RecordsToggle, RowAction } from '@/components/ui/RecordActions'
import { Table, type Column } from '@/components/ui/Table'
import { usePagedRows } from '@/components/ui/usePagedRows'
import type { Allocation, BudgetLine, FinancialRecord } from '../api/types'
import { useLineMutations, useRecordMutations } from '../hooks/useBudgetMutations'
import { useEventBudget } from '../hooks/useEventBudget'
import { useEventFinanceAccess } from '../hooks/useFinanceAccess'
import { useOpenReceipt } from '../hooks/useReceiptUpload'
import { wordsOf } from '../model/enums'
import { budgetTotals, spendingOf, spentByLine, type BudgetTotals } from '../model/totals'
import {
  confirmArchiveLine,
  confirmArchiveRecord,
  confirmDeleteLine,
  confirmRestoreLine,
  confirmRestoreRecord,
} from '../model/viewModels'
import { BudgetLineForm, FinancialRecordForm } from './BudgetForms'
import { EventNote } from './EventNote'
import { ErrorNote, LoadFailure, Money, QuietNote, Remaining } from './parts'
import { ReceiptAttachControl } from './ReceiptAttachControl'
import { stepsColumn } from './stepsColumn'
import { useQuestion } from './useQuestion'

interface Props {
  eventId: string
  readOnly: boolean
}

type Open = { form: 'line' | 'record' | 'receipt'; id: string | null } | null

const noLines: BudgetLine[] = []
const noRecords: FinancialRecord[] = []
const noAllocations: Allocation[] = []

const totalColumns: Column<BudgetTotals>[] = [
  { header: 'Currency', accessor: (t) => <span className="font-medium">{t.currency}</span>, sortValue: (t) => t.currency },
  { header: 'Planned', accessor: (t) => <Money minor={t.planned} currency={t.currency} />, align: 'right', sortValue: (t) => t.planned },
  { header: 'Spent', accessor: (t) => <Money minor={t.spent} currency={t.currency} />, align: 'right', sortValue: (t) => t.spent },
  { header: 'Remaining', accessor: (t) => <Remaining minor={t.planned - t.spent} currency={t.currency} />, align: 'right', sortValue: (t) => t.planned - t.spent },
  { header: 'Income', accessor: (t) => <Money minor={t.income} currency={t.currency} />, align: 'right', sortValue: (t) => t.income },
]

const reasonColumn = <T extends { archive_reason: string }>(): Column<T> => ({
  header: 'Archive reason',
  accessor: (row) => row.archive_reason || unknown(),
  sortValue: (row) => row.archive_reason,
})

export function EventBudget({ eventId, readOnly }: Readonly<Props>) {
  const access = useEventFinanceAccess(eventId)
  if (!access.canView) return <EventNote title="Budget and spending" keepsEvent={access.keepsEvent} />
  return <OpenBudget eventId={eventId} readOnly={readOnly} />
}

function OpenBudget({ eventId, readOnly }: Readonly<Props>) {
  const headingId = useId()
  const { canEditBudget, canDeleteBudget } = useEventFinanceAccess(eventId)
  const [archived, setArchived] = useState(false)
  const [open, setOpen] = useState<Open>(null)
  const budget = useEventBudget(eventId, { archived, enabled: true })
  const line = useLineMutations(eventId)
  const record = useRecordMutations(eventId)
  const lineQuestion = useQuestion(line.form)
  const recordQuestion = useQuestion(record.form)
  const receipt = useOpenReceipt()

  const lines = budget.lines.data?.items ?? noLines
  const records = budget.records.data?.items ?? noRecords
  const allocations = budget.allocations.data?.items ?? noAllocations
  const oldLines = budget.oldLines.data?.items ?? noLines
  const shownLines = archived ? oldLines : lines
  const shownRecords = archived ? (budget.oldRecords.data?.items ?? noRecords) : records
  const isPartial = [budget.lines, budget.records, budget.allocations].some((list) => list.data?.isPartial === true)
  const spending = useMemo(() => spendingOf(records, allocations), [records, allocations])
  const totals = useMemo(() => budgetTotals(lines, records, spending), [lines, records, spending])
  const spent = useMemo(() => spentByLine(spending), [spending])
  const lineNames = useMemo(() => new Map([...oldLines, ...lines].map((l) => [l.id, l.description])), [lines, oldLines])
  const canEdit = canEditBudget && !readOnly
  const canDelete = canDeleteBudget && !readOnly
  const busy = line.form.busy || record.form.busy
  const start = (form: 'line' | 'record', id: string | null = null) => () => {
    line.form.clear()
    record.form.clear()
    lineQuestion.say(null)
    recordQuestion.say(null)
    setOpen({ form, id })
  }
  const spentOn = (l: BudgetLine) => spent.get(l.id) ?? 0

  const lineColumns: Column<BudgetLine>[] = [
    { header: 'Budget line', accessor: (l) => named(l.description, wordsOf(l.category)), sortValue: (l) => l.description },
    { header: 'Planned', accessor: (l) => <Money minor={l.planned_minor} currency={l.currency} />, align: 'right', sortValue: (l) => l.planned_minor },
    ...(archived || isPartial
      ? []
      : [
          { header: 'Spent', accessor: (l: BudgetLine) => <Money minor={spentOn(l)} currency={l.currency} />, align: 'right' as const, sortValue: spentOn },
          {
            header: 'Remaining',
            accessor: (l: BudgetLine) => <Remaining minor={l.planned_minor - spentOn(l)} currency={l.currency} />,
            align: 'right' as const,
            sortValue: (l: BudgetLine) => l.planned_minor - spentOn(l),
          },
        ]),
    ...(archived ? [reasonColumn<BudgetLine>()] : []),
    ...stepsColumn(
      shownLines,
      (l) => [
        canEdit && !archived && { label: 'Edit', run: start('line', l.id) },
        canEdit &&
          !archived && {
            label: 'Archive',
            run: lineQuestion.ask(confirmArchiveLine(l), (reason, saved) => line.archive(l, reason, saved), `“${l.description}” is archived.`),
          },
        canEdit &&
          archived && {
            label: 'Restore',
            run: lineQuestion.ask(confirmRestoreLine(l), (_, saved) => line.restore(l, saved), `“${l.description}” is restored.`),
          },
        canDelete &&
          archived && {
            label: 'Delete',
            danger: true,
            run: lineQuestion.ask(confirmDeleteLine(l), (_, saved) => line.remove(l, saved), `“${l.description}” is deleted.`),
          },
      ],
      busy,
    ),
  ]

  const recordColumns: Column<FinancialRecord>[] = [
    { header: 'Date', accessor: (r) => date(r.occurred_on), sortValue: (r) => r.occurred_on },
    { header: 'Record', accessor: (r) => named(r.description, r.reference || 'No reference'), sortValue: (r) => r.description },
    {
      header: 'Budget line',
      accessor: (r) => (r.budget_line_id ? (lineNames.get(r.budget_line_id) ?? unknown('An archived line')) : unknown('Not charged to a line')),
      sortValue: (r) => (r.budget_line_id ? lineNames.get(r.budget_line_id) : undefined),
    },
    { header: 'Paid to or received from', accessor: (r) => r.counterparty, sortValue: (r) => r.counterparty },
    {
      header: 'Amount',
      accessor: (r) => stacked(<Money minor={r.amount_minor} currency={r.currency} />, wordsOf(r.kind)),
      align: 'right',
      sortValue: (r) => r.amount_minor,
    },
    {
      header: 'Receipt',
      accessor: ({ receipt_document_id: id }) =>
        id && canEditBudget ? (
          <RowAction label={receipt.opening === id ? 'Opening…' : 'Open'} disabled={receipt.opening !== null} onClick={() => void receipt.open(id)} />
        ) : (
          unknown(id ? 'Attached' : 'None')
        ),
    },
    ...(archived ? [reasonColumn<FinancialRecord>()] : []),
    ...stepsColumn(
      shownRecords,
      (r) => [
        canEdit && !archived && { label: r.receipt_document_id ? 'Replace receipt' : 'Attach receipt', run: () => setOpen({ form: 'receipt', id: r.id }) },
        canEdit && !archived && { label: 'Edit', run: start('record', r.id) },
        canEdit &&
          !archived && {
            label: 'Archive',
            run: recordQuestion.ask(confirmArchiveRecord(r), (reason, saved) => record.archive(r, reason, saved), `“${r.description}” is archived.`),
          },
        canEdit &&
          archived && {
            label: 'Restore',
            run: recordQuestion.ask(confirmRestoreRecord(r), (_, saved) => record.restore(r, saved), `“${r.description}” is restored.`),
          },
      ],
      busy,
    ),
  ]
  const pagedLines = usePagedRows(shownLines, 'budget lines', lineColumns)
  const pagedRecords = usePagedRows(shownRecords, 'records', recordColumns)

  const shownLists = archived ? [budget.lines, budget.oldLines, budget.oldRecords] : [budget.lines, budget.records, budget.allocations]
  const isLoading = shownLists.some((list) => list.isPending)
  const failed = shownLists.filter((list) => list.isError && !list.data)
  const openLine = open?.form === 'line' ? (lines.find((l) => l.id === open.id) ?? null) : null
  const openRecord = open?.form === 'record' || open?.form === 'receipt' ? (records.find((r) => r.id === open.id) ?? null) : null

  const close = () => setOpen(null)
  const finish = (say: (text: string) => void, text: string) => () => {
    setOpen(null)
    say(text)
  }

  return (
    <section aria-labelledby={headingId} className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 id={headingId} className="text-sm font-semibold text-ink">
            Budget and spending
          </h2>
          <QuietNote>Totals are kept per currency and never added across currencies. Spending counts allocations once they are paid.</QuietNote>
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
          {canEdit && !archived && (
            <>
              <Button onClick={start('line')}>
                <Plus className="size-4" aria-hidden="true" />
                Budget line
              </Button>
              <Button onClick={start('record')}>
                <Plus className="size-4" aria-hidden="true" />
                Payment or income
              </Button>
            </>
          )}
        </div>
      </div>
      {readOnly && <QuietNote>This event is archived, so its budget cannot be changed until it is restored.</QuietNote>}
      {lineQuestion.note}
      {recordQuestion.note}
      <ErrorNote message={receipt.error} />
      {failed.length > 0 && (
        <LoadFailure
          message={failed[0].error?.message || 'The budget could not be loaded.'}
          busy={failed.some((list) => list.isFetching)}
          retry={() => Promise.all(failed.map((list) => list.refetch()))}
        />
      )}
      {failed.length === 0 && isLoading && <QuietNote>Loading budget…</QuietNote>}
      {failed.length === 0 && !isLoading && (
        <div className="animate-content-in space-y-4">
          {!archived && isPartial && <QuietNote>This event has more records than this page can add up, so no totals are shown. An export has them all.</QuietNote>}
          {!archived && !isPartial && totals.length > 0 && <Table columns={totalColumns} rows={totals} rowKey={(t) => t.currency} />}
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

      {open?.form === 'line' && (
        <BudgetLineForm
          key={open.id ?? 'new'}
          eventId={eventId}
          mutations={line}
          isNew={open.id === null}
          latest={openLine}
          onClose={close}
          onSaved={finish(lineQuestion.say, 'The budget line is saved.')}
        />
      )}
      {open?.form === 'record' && (
        <FinancialRecordForm
          key={open.id ?? 'new'}
          mutations={record}
          lines={lines}
          isNew={open.id === null}
          latest={openRecord}
          onClose={close}
          onSaved={finish(recordQuestion.say, 'The record is saved.')}
        />
      )}
      {open?.form === 'receipt' && openRecord && (
        <ReceiptAttachControl key={open.id} record={openRecord} onClose={close} onAttached={finish(recordQuestion.say, 'The receipt is attached.')} />
      )}
      {/* An open form shows the identity check itself, so only one copy of it is on the page. */}
      {open?.form !== 'line' && lineQuestion.dialog}
      {open?.form !== 'record' && recordQuestion.dialog}
    </section>
  )
}
