import { useState } from 'react'
import { Plus } from 'lucide-react'
import { named } from '@/components/programme/cells'
import { Button } from '@/components/ui/Button'
import { StatusPill } from '@/components/ui/StatusPill'
import { Table, type Column } from '@/components/ui/Table'
import { organizationContext } from '@/lib/authContext'
import { formatDate } from '@/lib/dates'
import { formatMoney } from '@/lib/money'
import { refusal } from '@/lib/permissions'
import { useSignedInUser } from '@/lib/session'
import type { FxQuote, FxTransfer } from '../api/fxTypes'
import type { FundPool } from '../api/types'
import { rowsOf } from '../hooks/paging'
import { usePoolAccess } from '../hooks/useFinanceAccess'
import { useFxQuotes, useFxTransfers, useQuoteMutations, useTransferMutations } from '../hooks/useFx'
import { usePools } from '../hooks/usePools'
import {
  confirmApproveQuote,
  confirmApproveTransfer,
  confirmCancelTransfer,
  confirmSettleTransfer,
  isWaiting,
  pairText,
  quoteBadge,
  quoteSaved,
  transferBadges,
  transferTerms,
  transferView,
} from '../model/fxViews'
import { freeIn } from '../model/pools'
import { FxLotDrawer } from './FxLotDrawer'
import { FxQuoteForm } from './FxQuoteForm'
import { FxWireDialog } from './FxWireDialog'
import { LedgerMoney } from './ledgerParts'
import { ErrorNote, LoadFailure, LoadMore, QuietNote } from './parts'
import { stepsColumn } from './stepsColumn'
import { useQuestion } from './useQuestion'

/** Money in every currency the organization holds: moving it between them, and what it cost. */
export function TreasuryFxConsole() {
  const user = useSignedInUser()
  const { canView } = usePoolAccess()
  if (!canView) return <ErrorNote message={refusal(user, 'finance.pool.view', organizationContext())} />
  return <Console />
}

function Console() {
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-ink">Currency exchange</h1>
        <QuietNote>Fund pools by currency. To move money between them, one person starts it, another approves it, and someone other than the first records that it arrived. The rate may be no more than 3 days old.</QuietNote>
      </div>
      <PoolsAndTransfers />
      <Rates />
    </div>
  )
}

function PoolCard({ pool, onLots, onMove }: Readonly<{ pool: FundPool; onLots: () => void; onMove: (() => void) | null }>) {
  return (
    <li className="flex flex-col gap-3 rounded-lg border border-line p-4">
      <div>
        <p className="text-xs text-ink-soft">{pool.code}</p>
        <h3 className="text-sm font-semibold text-ink">{pool.name}</h3>
        <p className="mt-1 text-lg font-bold text-ink tabular-nums">{formatMoney(pool.balance_minor, pool.currency)}</p>
        {pool.encumbered_minor > 0 && <p className="text-xs text-ink-soft">{formatMoney(freeIn(pool), pool.currency)} of it is not reserved</p>}
      </div>
      <div className="mt-auto flex flex-wrap gap-2">
        <Button size="sm" aria-label={`What the money in ${pool.name} cost`} onClick={onLots}>
          Cost
        </Button>
        {onMove && (
          <Button size="sm" aria-label={`Move money out of ${pool.name} into another currency`} onClick={onMove}>
            Exchange
          </Button>
        )}
      </div>
    </li>
  )
}

function PoolsAndTransfers() {
  const { personId, canManage, canDecide } = usePoolAccess()
  const pools = usePools({ archived: false, enabled: true })
  const transfers = useFxTransfers()
  const mutations = useTransferMutations()
  const question = useQuestion(mutations.form)
  const [lotsOf, setLotsOf] = useState<string | null>(null)
  const [movingFrom, setMovingFrom] = useState<string | null>(null)
  const held = rowsOf(pools.data)
  const rows = rowsOf(transfers.data)
  const opened = held.find((p) => p.id === lotsOf)

  const columns: Column<FxTransfer>[] = [
    { header: 'Started', accessor: (t) => formatDate(t.initiated_at) },
    { header: 'Transfer', accessor: (t) => named(`${t.source_pool_code} to ${t.dest_pool_code}`, t.reference || 'No reference') },
    { header: 'Leaves', align: 'right', accessor: (t) => <LedgerMoney minor={t.source_debited_minor} currency={t.source_currency} /> },
    { header: 'Arrives', align: 'right', accessor: (t) => <LedgerMoney minor={t.settled_dest_minor} currency={t.dest_currency} /> },
    {
      header: 'Progress',
      accessor: (t) => {
        const { detail, note } = transferView(t, personId)
        const badge = transferBadges[t.status]
        return (
          <span className="block space-y-1">
            <StatusPill label={badge.label} tone={badge.tone} />
            <span className="block text-xs text-ink-soft">{transferTerms(t)}</span>
            <span className="block text-xs text-ink-soft">{detail}</span>
            {note && <span className="block text-xs text-ink-soft">{note}</span>}
          </span>
        )
      },
    },
    ...stepsColumn(
      rows,
      (t) => {
        const view = transferView(t, personId)
        return [
          canDecide && view.canApprove && { label: 'Approve', run: question.ask(confirmApproveTransfer(t), (_, saved) => mutations.move(t, 'approve', saved), 'The transfer is approved. Settle it once the money has arrived.') },
          canManage && view.canSettle && { label: 'Settle', run: question.ask(confirmSettleTransfer(t), (_, saved) => mutations.move(t, 'settle', saved), 'The transfer is settled and in the ledger.') },
          canManage && view.canCancel && { label: 'Cancel', danger: true, run: question.ask(confirmCancelTransfer(t), (reason, saved) => mutations.cancel(t, reason, saved), 'The transfer is cancelled. No money moved.') },
        ]
      },
      mutations.form.busy,
    ),
  ]

  return (
    <>
      <section aria-label="Fund pools" className="space-y-3">
        {pools.isError && !pools.data && <LoadFailure message={pools.error.message || 'The fund pools could not be loaded.'} retry={() => pools.refetch()} busy={pools.isFetching} />}
        {pools.isPending && <QuietNote>Loading fund pools…</QuietNote>}
        {pools.data && held.length === 0 && <QuietNote>No fund pools yet.</QuietNote>}
        <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          {held.map((pool) => (
            <PoolCard
              key={pool.id}
              pool={pool}
              onLots={() => setLotsOf(pool.id)}
              onMove={
                canManage && held.some((other) => other.currency !== pool.currency)
                  ? () => {
                      mutations.form.clear()
                      question.say(null)
                      setMovingFrom(pool.id)
                    }
                  : null
              }
            />
          ))}
        </ul>
        <LoadMore list={pools} what="pools" />
      </section>

      <section aria-label="Transfers" className="space-y-3">
        <h2 className="text-sm font-semibold text-ink">Transfers</h2>
        {question.note}
        {transfers.isError && !transfers.data ? (
          <LoadFailure message={transfers.error.message || 'The transfers could not be loaded.'} retry={() => transfers.refetch()} busy={transfers.isFetching} />
        ) : (
          <Table columns={columns} rows={rows} rowKey={(t) => t.id} loading={transfers.isPending} emptyMessage="No money has been moved between currencies yet." />
        )}
        <LoadMore list={transfers} what="transfers" />
      </section>

      {opened && <FxLotDrawer key={opened.id} pool={opened} onClose={() => setLotsOf(null)} />}
      {movingFrom && (
        <FxWireDialog
          key={movingFrom}
          pools={held}
          sourceId={movingFrom}
          mutations={mutations}
          onClose={() => setMovingFrom(null)}
          onSaved={() => {
            setMovingFrom(null)
            question.say('The transfer is sent. Someone else has to approve it.')
          }}
        />
      )}
      {/* The open dialog shows the identity check itself, so only one copy of it is on the page. */}
      {movingFrom === null && question.dialog}
    </>
  )
}

function Rates() {
  const { personId, canManage } = usePoolAccess()
  const quotes = useFxQuotes()
  const mutations = useQuoteMutations()
  const question = useQuestion(mutations.form)
  const [isAdding, setIsAdding] = useState(false)
  const rows = rowsOf(quotes.data)

  const columns: Column<FxQuote>[] = [
    { header: 'Day', accessor: (q) => formatDate(q.effective_date) },
    { header: 'Rate', accessor: (q) => named(pairText(q), q.quote_source) },
    {
      header: 'State',
      accessor: (q) => {
        const badge = quoteBadge(q)
        const people = [`Recorded by ${q.recorded_by.name}`, ...(q.approved_by ? [`approved by ${q.approved_by.name}`] : [])]
        return (
          <span className="block space-y-1">
            <StatusPill label={badge.label} tone={badge.tone} />
            <span className="block text-xs text-ink-soft">{people.join(', ')}</span>
          </span>
        )
      },
    },
    ...stepsColumn(
      rows,
      (q) => [
        canManage &&
          isWaiting(q) &&
          q.recorded_by.id !== personId && {
            label: 'Approve',
            run: question.ask(confirmApproveQuote(q), (_, saved) => mutations.approve(q, saved), `${pairText(q)} is approved.`),
          },
      ],
      mutations.form.busy,
    ),
  ]

  return (
    <section aria-label="Exchange rates" className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-sm font-semibold text-ink">Exchange rates</h2>
        {canManage && (
          <Button
            onClick={() => {
              mutations.form.clear()
              question.say(null)
              setIsAdding(true)
            }}
          >
            <Plus className="size-4" aria-hidden="true" />
            Exchange rate
          </Button>
        )}
      </div>
      {question.note}
      {quotes.isError && !quotes.data ? (
        <LoadFailure message={quotes.error.message || 'The exchange rates could not be loaded.'} retry={() => quotes.refetch()} busy={quotes.isFetching} />
      ) : (
        <Table columns={columns} rows={rows} rowKey={(q) => q.id} loading={quotes.isPending} emptyMessage="No exchange rates yet. Money in other currencies cannot be recorded without one." />
      )}
      <LoadMore list={quotes} what="rates" />
      {isAdding && (
        <FxQuoteForm
          mutations={mutations}
          onClose={() => setIsAdding(false)}
          onSaved={(saved) => {
            setIsAdding(false)
            question.say(quoteSaved(saved))
          }}
        />
      )}
      {!isAdding && question.dialog}
    </section>
  )
}
