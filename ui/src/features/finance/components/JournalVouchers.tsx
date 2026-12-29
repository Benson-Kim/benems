import { useState } from 'react'
import { Plus } from 'lucide-react'
import { named } from '@/components/programme/cells'
import { Button } from '@/components/ui/Button'
import { StatusPill } from '@/components/ui/StatusPill'
import { Table, type Column } from '@/components/ui/Table'
import { formatDate } from '@/lib/dates'
import type { Voucher } from '../api/ledgerTypes'
import { rowsOf } from '../hooks/paging'
import { useLedgerAccess, useVoucherMutations, useVouchers } from '../hooks/useLedger'
import { confirmApproveVoucher, confirmCancelVoucher, confirmSubmitVoucher, SEALED, voucherView } from '../model/ledgerViews'
import { LinesPanel } from './ledgerParts'
import { LoadFailure, LoadMore, QuietNote } from './parts'
import { ReversalDialog } from './ReversalDialog'
import { stepsColumn, type Step } from './stepsColumn'
import { useQuestion } from './useQuestion'
import { VoucherForm } from './VoucherForm'

type Open = { form: 'voucher'; voucher: Voucher | null } | { form: 'reversal'; voucher: Voucher; entryId: string } | null

/** Entries people write by hand, from draft to approval. */
export function JournalVouchers() {
  const { personId, canKeep, canApprove } = useLedgerAccess()
  const vouchers = useVouchers()
  const mutations = useVoucherMutations()
  const question = useQuestion(mutations.form)
  const [open, setOpen] = useState<Open>(null)
  const [shownId, setShownId] = useState<string | null>(null)
  const rows = rowsOf(vouchers.data)
  const shown = rows.find((v) => v.id === shownId)

  const start = (next: Open) => () => {
    mutations.form.clear()
    question.say(null)
    setOpen(next)
  }
  const close = () => setOpen(null)
  const finish = (text: string) => () => {
    setOpen(null)
    question.say(text)
  }

  const approval = (v: Voucher): Step => ({
    label: 'Approve',
    run: v.reverses_batch_id
      ? start({ form: 'reversal', voucher: v, entryId: v.reverses_batch_id })
      : question.ask(confirmApproveVoucher(v), (_, saved) => mutations.approve(v, saved), 'The voucher is in the ledger.'),
  })
  const stepsFor = (v: Voucher): (Step | false)[] => {
    const view = voucherView(v, personId)
    return [
      { label: 'Lines', expanded: shownId === v.id, run: () => setShownId(shownId === v.id ? null : v.id) },
      canKeep && view.canEdit && { label: 'Edit', run: start({ form: 'voucher', voucher: v }) },
      canKeep &&
        view.canSubmit && { label: 'Submit', run: question.ask(confirmSubmitVoucher(v), (_, saved) => mutations.submit(v, saved), 'The voucher is sent. Someone else has to approve it.') },
      canApprove && view.canApprove && approval(v),
      (canKeep || canApprove) &&
        view.canCancel && {
          label: 'Cancel',
          danger: true,
          run: question.ask(confirmCancelVoucher(v), (reason, saved) => mutations.cancel(v, reason, saved), 'The voucher is cancelled.'),
        },
    ]
  }

  const columns: Column<Voucher>[] = [
    { header: 'Voucher', accessor: (v) => named(v.description, v.accounting_date ? formatDate(v.accounting_date) : 'Undoes an entry, dated when it is approved') },
    {
      header: 'Progress',
      accessor: (v) => {
        const { badge, detail, ownPart } = voucherView(v, personId)
        return (
          <span className="block space-y-1">
            <StatusPill label={badge.label} tone={badge.tone} />
            <span className="block text-xs text-ink-soft">{detail}</span>
            {v.is_safeguarding_sealed && <span className="block text-xs text-ink-soft">{SEALED}</span>}
            {ownPart && <span className="block text-xs text-ink-soft">{ownPart}</span>}
          </span>
        )
      },
    },
    ...stepsColumn(rows, stepsFor, mutations.form.busy),
  ]

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <QuietNote>For what no other page records, such as bank charges. One person prepares a voucher and another approves it.</QuietNote>
        {canKeep && (
          <Button onClick={start({ form: 'voucher', voucher: null })}>
            <Plus className="size-4" aria-hidden="true" />
            Voucher
          </Button>
        )}
      </div>
      {question.note}
      {vouchers.isError && !vouchers.data ? (
        <LoadFailure message={vouchers.error.message || 'The vouchers could not be loaded.'} retry={() => vouchers.refetch()} busy={vouchers.isFetching} />
      ) : (
        <Table columns={columns} rows={rows} rowKey={(v) => v.id} loading={vouchers.isPending} emptyMessage="No vouchers yet." />
      )}
      <LoadMore list={vouchers} what="vouchers" />
      {shown && (
        <LinesPanel key={shown.id} title={shown.description} lines={shown.lines}>
          {shown.is_safeguarding_sealed && <QuietNote>{SEALED}. Only people cleared for that see it.</QuietNote>}
        </LinesPanel>
      )}
      {open?.form === 'voucher' && (
        <VoucherForm key={open.voucher?.id ?? 'new'} voucher={open.voucher} mutations={mutations} onClose={close} onSaved={finish('The draft is saved. Submit it when it is ready.')} />
      )}
      {open?.form === 'reversal' && (
        <ReversalDialog key={open.entryId} entryId={open.entryId} voucher={open.voucher} mutations={mutations} onClose={close} onSaved={finish('The entry is undone.')} />
      )}
      {/* The open form shows the identity check itself, so only one copy of it is on the page. */}
      {open === null && question.dialog}
    </div>
  )
}
