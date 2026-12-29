import { useState } from 'react'
import { named } from '@/components/programme/cells'
import { Table, type Column } from '@/components/ui/Table'
import { formatDate } from '@/lib/dates'
import type { JournalEntry } from '../api/ledgerTypes'
import { rowsOf } from '../hooks/paging'
import { useJournalEntries, useLedgerAccess, useVoucherMutations } from '../hooks/useLedger'
import { balancesOf, sourceLabels } from '../model/ledger'
import { EntryLines, LedgerMoney } from './ledgerParts'
import { LoadFailure, LoadMore, QuietNote, SavedNote } from './parts'
import { ReversalDialog } from './ReversalDialog'
import { stepsColumn } from './stepsColumn'

const progressOf = (entry: JournalEntry) => {
  if (entry.reversed_by_batch_id) return 'Undone by a later entry'
  if (entry.reverses_batch_id) return 'Undoes an earlier entry'
  return entry.is_safeguarding_sealed ? 'Sealed for safeguarding' : ''
}

/** What is in the ledger, latest first, and asking for an entry to be undone. */
export function JournalEntries() {
  const { canKeep } = useLedgerAccess()
  const entries = useJournalEntries()
  const mutations = useVoucherMutations()
  const [openId, setOpenId] = useState<string | null>(null)
  const [undoingId, setUndoingId] = useState<string | null>(null)
  const [note, setNote] = useState<string | null>(null)
  const rows = rowsOf(entries.data)
  const open = rows.find((entry) => entry.id === openId)

  const columns: Column<JournalEntry>[] = [
    { header: 'Date', accessor: (e) => formatDate(e.accounting_date) },
    { header: 'Entry', accessor: (e) => named(e.description, [sourceLabels[e.source_kind], progressOf(e)].filter(Boolean).join('. ')) },
    { header: 'Posted by', accessor: (e) => e.posted_by.name },
    {
      header: 'Amount',
      align: 'right',
      accessor: (e) => (
        <span className="block">
          {balancesOf(e.lines).map(({ currency, debit }) => (
            <span key={currency} className="block">
              <LedgerMoney minor={debit} currency={currency} />
            </span>
          ))}
        </span>
      ),
    },
    ...stepsColumn(
      rows,
      (e) => [
        { label: openId === e.id ? 'Hide' : 'Lines', run: () => setOpenId(openId === e.id ? null : e.id) },
        canKeep &&
          e.reversal_target !== null && {
            label: 'Undo',
            run: () => {
              mutations.form.clear()
              setNote(null)
              setUndoingId(e.id)
            },
          },
      ],
      mutations.form.busy,
    ),
  ]

  return (
    <div className="space-y-4">
      <SavedNote message={note} />
      {entries.isError && !entries.data ? (
        <LoadFailure message={entries.error.message || 'The entries could not be loaded.'} retry={() => entries.refetch()} busy={entries.isFetching} />
      ) : (
        <Table columns={columns} rows={rows} rowKey={(e) => e.id} loading={entries.isPending} emptyMessage="Nothing is in the ledger yet." />
      )}
      <LoadMore list={entries} what="entries" />
      {open && (
        <section aria-label={open.description} className="space-y-2 rounded-lg border border-line p-4">
          <h2 className="text-sm font-semibold text-ink">{open.description}</h2>
          <EntryLines lines={open.lines} />
          {open.reversal_refusal && <QuietNote>{open.reversal_refusal}</QuietNote>}
        </section>
      )}
      {undoingId && (
        <ReversalDialog
          key={undoingId}
          entryId={undoingId}
          voucher={null}
          mutations={mutations}
          onClose={() => setUndoingId(null)}
          onSaved={() => {
            setUndoingId(null)
            setNote('The request is under Vouchers. Another person has to approve it before the entry is undone.')
          }}
        />
      )}
    </div>
  )
}
