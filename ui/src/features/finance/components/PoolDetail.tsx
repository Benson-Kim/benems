import { useState } from 'react'
import { date, named } from '@/components/programme/cells'
import { Button } from '@/components/ui/Button'
import { StatusPill } from '@/components/ui/StatusPill'
import { Table, type Column } from '@/components/ui/Table'
import { formatMoney } from '@/lib/money'
import type { FundPool, PoolMovement, PoolWithdrawal } from '../api/types'
import { rowsOf } from '../hooks/paging'
import { usePoolAccess } from '../hooks/useFinanceAccess'
import { usePoolMovements, usePoolWithdrawals, useRefundMutations, useWithdrawalMutations } from '../hooks/usePools'
import { movementLabels, withdrawalBadges } from '../model/enums'
import { costText } from '../model/fxViews'
import { confirmApproveWithdrawal, confirmPayWithdrawal, confirmRejectWithdrawal, withdrawalView } from '../model/viewModels'
import { LoadFailure, LoadMore, Money, QuietNote } from './parts'
import { RefundForm, WithdrawalForm } from './PoolForms'
import { stepsColumn } from './stepsColumn'
import { useQuestion } from './useQuestion'

const movementColumns: Column<PoolMovement>[] = [
  { header: 'Recorded', accessor: (m) => date(m.recorded_at) },
  { header: 'Movement', accessor: (m) => named(movementLabels[m.kind], [m.reference || 'No reference', costText(m) && `cost ${costText(m)}`].filter(Boolean).join(', ')) },
  { header: 'By', accessor: (m) => m.recorded_by.name },
  { header: 'Amount', accessor: (m) => <Money minor={m.delta_minor} currency={m.currency} />, align: 'right' },
]

/** A pool's withdrawals and its ledger, newest first. */
export function PoolDetail({ pool }: Readonly<{ pool: FundPool }>) {
  const { personId, canAsk, canDecide, canManage } = usePoolAccess()
  const [isAsking, setIsAsking] = useState(false)
  const [refunded, setRefunded] = useState<PoolMovement | null>(null)
  const mutations = useWithdrawalMutations()
  const refunds = useRefundMutations(pool.id)
  const question = useQuestion(mutations.form)
  const withdrawals = usePoolWithdrawals(pool.id)
  const movements = usePoolMovements(pool.id)
  const isOpen = pool.archived_at === null
  const asked = rowsOf(withdrawals.data)
  const moved = rowsOf(movements.data)

  const ledgerColumns: Column<PoolMovement>[] = [
    ...movementColumns,
    ...stepsColumn(
      moved,
      (m) => [
        canManage &&
          isOpen &&
          m.refundable_minor > 0 && {
            label: 'Record refund',
            run: () => {
              refunds.form.clear()
              question.say(null)
              setRefunded(m)
            },
          },
      ],
      refunds.form.busy || mutations.form.busy,
    ),
  ]

  const withdrawalColumns: Column<PoolWithdrawal>[] = [
    { header: 'Withdrawal', accessor: (w) => named(w.purpose, w.reference || 'No reference') },
    { header: 'Amount', accessor: (w) => <Money minor={w.amount_minor} currency={w.currency} />, align: 'right' },
    {
      header: 'Progress',
      accessor: (w) => {
        const { detail, ownPart } = withdrawalView(w, personId)
        const badge = withdrawalBadges[w.status]
        return (
          <span className="block space-y-1">
            <StatusPill label={badge.label} tone={badge.tone} />
            <span className="block text-xs text-ink-soft">{detail}</span>
            {ownPart && <span className="block text-xs text-ink-soft">{ownPart}</span>}
          </span>
        )
      },
    },
    ...stepsColumn(
      asked,
      (w) => {
        const view = withdrawalView(w, personId)
        const amount = formatMoney(w.amount_minor, w.currency)
        return [
          canDecide &&
            view.canApprove && {
              label: 'Approve',
              run: question.ask(confirmApproveWithdrawal(w), (note, saved) => mutations.approve(w, note, saved), `The withdrawal of ${amount} is approved. A third person pays it out.`),
            },
          canManage &&
            view.canPay && {
              label: 'Pay out',
              run: question.ask(confirmPayWithdrawal(w), (_, saved) => mutations.payOut(w, saved), `${amount} is paid out.`),
            },
          canDecide &&
            view.canReject && {
              label: 'Reject',
              danger: true,
              run: question.ask(confirmRejectWithdrawal(w), (note, saved) => mutations.reject(w, note, saved), `The withdrawal of ${amount} is rejected.`),
            },
        ]
      },
      mutations.form.busy,
    ),
  ]

  return (
    <section aria-label={pool.name} className="space-y-4 rounded-lg border border-line p-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold text-ink">{pool.name}</h2>
          <QuietNote>Holds {formatMoney(pool.balance_minor, pool.currency)}</QuietNote>
        </div>
        {canAsk && isOpen && (
          <Button
            onClick={() => {
              mutations.form.clear()
              question.say(null)
              setIsAsking(true)
            }}
          >
            Ask for a withdrawal
          </Button>
        )}
      </div>
      {question.note}

      <div className="space-y-2">
        <h3 className="text-xs font-semibold text-ink">Withdrawals</h3>
        {withdrawals.isError && !withdrawals.data ? (
          <LoadFailure message={withdrawals.error.message || 'The withdrawals could not be loaded.'} retry={() => withdrawals.refetch()} busy={withdrawals.isFetching} />
        ) : (
          <Table columns={withdrawalColumns} rows={asked} rowKey={(w) => w.id} loading={withdrawals.isPending} emptyMessage="Nobody has asked for a withdrawal." />
        )}
        <LoadMore list={withdrawals} what="withdrawals" />
      </div>

      <div className="space-y-2">
        <h3 className="text-xs font-semibold text-ink">Ledger</h3>
        <QuietNote>Every movement of money in or out. Nothing here is ever changed or removed.</QuietNote>
        {movements.isError && !movements.data ? (
          <LoadFailure message={movements.error.message || 'The ledger could not be loaded.'} retry={() => movements.refetch()} busy={movements.isFetching} />
        ) : (
          <Table columns={ledgerColumns} rows={moved} rowKey={(m) => m.id} loading={movements.isPending} emptyMessage="No money has moved yet." />
        )}
        <LoadMore list={movements} what="movements" />
      </div>

      {isAsking && (
        <WithdrawalForm
          pool={pool}
          mutations={mutations}
          onClose={() => setIsAsking(false)}
          onSaved={() => {
            setIsAsking(false)
            question.say('The request is sent. Someone else has to approve it.')
          }}
        />
      )}
      {refunded && (
        <RefundForm
          payment={refunded}
          mutations={refunds}
          onClose={() => setRefunded(null)}
          onSaved={() => {
            setRefunded(null)
            question.say('The refund is recorded and the money is back in the pool.')
          }}
        />
      )}
      {/* The open form shows the identity check itself, so only one copy of it is on the page. */}
      {!isAsking && !refunded && question.dialog}
    </section>
  )
}
