import { useEffect, useId, useState } from 'react'
import { Button } from '@/components/ui/Button'
import { Modal } from '@/components/ui/Modal'
import { TextArea } from '@/components/ui/TextArea'
import { formatDate } from '@/lib/dates'
import { labelClass } from '@/lib/formStyles'
import type { JournalEntry, Voucher } from '../api/ledgerTypes'
import { useJournalEntry, type VoucherMutations } from '../hooks/useLedger'
import { reversalOf } from '../model/ledger'
import { NO_NAMES, SEALED, targetText } from '../model/ledgerViews'
import { MAX_TEXT, reasonProblem } from '../model/validation'
import { EntryLines } from './ledgerParts'
import { ErrorNote, LoadFailure, QuietNote } from './parts'

interface Props {
  entryId: string
  /** The request being approved, or null when somebody is making one. */
  voucher: Voucher | null
  mutations: VoucherMutations
  onClose: () => void
  onSaved: () => void
}

/**
 * Undoing an entry, asked for by one person and approved by another. Both see the lines it posts and the period
 * it is counted in, as the server works it out now.
 */
export function ReversalDialog({ entryId, voucher, mutations, onClose, onSaved }: Readonly<Props>) {
  const reasonId = useId()
  const hintId = useId()
  const { form, askToReverse, approve } = mutations
  const entry = useJournalEntry(entryId)
  const [reason, setReason] = useState('')
  const [problem, setProblem] = useState<string | null>(null)
  const target = entry.data?.reversal_target ?? null
  const { refetch } = entry

  // Somebody may have closed or opened a period since, which moves the entry and gets the approval refused.
  useEffect(() => {
    if (form.error) void refetch()
  }, [form.error, refetch])

  const confirm = () => {
    if (voucher && target) return approve(voucher, onSaved, { fiscal_period_id: target.fiscal_period_id, accounting_date: target.accounting_date })
    const wrong = reasonProblem(reason)
    setProblem(wrong)
    if (!wrong) askToReverse(entryId, reason.trim(), onSaved)
  }
  const verb = voucher ? 'Approve and post' : 'Ask to undo it'

  return (
    <Modal
      open
      onClose={() => !form.busy && onClose()}
      title={voucher ? 'Approve undoing this entry?' : 'Undo this entry?'}
      footer={
        <>
          <Button disabled={form.busy} onClick={onClose}>
            {form.isOutdated ? 'Close' : 'Go back'}
          </Button>
          <Button variant={voucher ? 'danger' : 'primary'} disabled={form.busy || form.isOutdated || target === null || entry.isFetching} onClick={confirm}>
            {form.busy ? 'Saving…' : verb}
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        {entry.data && <Preview entry={entry.data} />}
        {entry.isPending && <QuietNote>Working out what this posts…</QuietNote>}
        {entry.isError && !entry.data && (
          <LoadFailure message={entry.error.message || 'The entry could not be loaded.'} retry={() => entry.refetch()} busy={entry.isFetching} />
        )}
        {voucher ? (
          <QuietNote>
            {voucher.prepared_by.name} asked for this: {voucher.description}
          </QuietNote>
        ) : (
          <div className="space-y-1.5">
            <label htmlFor={reasonId} className={labelClass}>
              Why it is undone
            </label>
            <TextArea id={reasonId} rows={3} maxLength={MAX_TEXT} value={reason} disabled={form.busy} aria-describedby={hintId} onChange={(e) => setReason(e.target.value)} />
            <p id={hintId} className="text-xs text-ink-soft">
              {NO_NAMES}
            </p>
            <QuietNote>Nothing changes until another person approves this.</QuietNote>
          </div>
        )}
        <ErrorNote message={problem ?? form.error} />
      </div>
      {form.modal}
    </Modal>
  )
}

function Preview({ entry }: Readonly<{ entry: JournalEntry }>) {
  const { reversal_target: target } = entry
  if (!target) return <ErrorNote message={entry.reversal_refusal ?? 'This entry can no longer be undone.'} />
  return (
    <div className="space-y-3">
      {entry.is_safeguarding_sealed && <QuietNote>{SEALED}. Only people cleared for that see this entry, and the one that undoes it.</QuietNote>}
      <p className="text-sm text-ink">
        A second entry takes back “{entry.description}” of {formatDate(entry.accounting_date)}. <strong>{targetText(target)}</strong>
        {target.fiscal_period_id === entry.fiscal_period_id ? '' : ' The period of the first entry is closed, so its figures stay as they were reported.'}
      </p>
      <EntryLines lines={reversalOf(entry.lines)} />
    </div>
  )
}
