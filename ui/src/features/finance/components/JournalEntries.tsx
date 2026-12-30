import { useState } from 'react'
import { named } from '@/components/programme/cells'
import { Table, type Column } from '@/components/ui/Table'
import { formatDate } from '@/lib/dates'
import type { JournalEntry } from '../api/ledgerTypes'
import { rowsOf } from '../hooks/paging'
import { useJournalEntries, useLedgerAccess, useVoucherMutations } from '../hooks/useLedger'
import { balancesOf, sourceLabels } from '../model/ledger'
import { SEALED } from '../model/ledgerViews'
import { LedgerMoney, LinesPanel } from './ledgerParts'
import { LoadFailure, LoadMore, QuietNote, SavedNote } from './parts'
import { ReversalDialog } from './ReversalDialog'
import { stepsColumn } from './stepsColumn'

const progressOf = (entry: JournalEntry) => {
  if (entry.reversed_by_batch_id) return 'Undone by a later entry'
  if (entry.reversal_voucher_id) return 'Someone asked to undo it'
  return entry.reverses_batch_id ? 'Undoes an earlier entry' : ''
}

const detailOf = (entry: JournalEntry) => [sourceLabels[entry.source_kind], progressOf(entry), entry.is_safeguarding_sealed && SEALED].filter(Boolean).join('. ')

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
    { header: 'Entry', accessor: (e) => named(e.description, detailOf(e)) },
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
        { label: 'Lines', expanded: openId === e.id, run: () => setOpenId(openId === e.id ? null : e.id) },
        canKeep &&
          e.reversal_target !== null &&
          e.reversal_voucher_id === null && {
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
        <LinesPanel key={open.id} title={open.description} lines={open.lines}>
          {open.reversal_refusal && <QuietNote>{open.reversal_refusal}</QuietNote>}
          {open.reversal_voucher_id && <QuietNote>Someone asked to undo this entry. The request waits for approval under Vouchers.</QuietNote>}
        </LinesPanel>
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
