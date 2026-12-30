import { useState } from 'react'
import { date, named } from '@/components/programme/cells'
import { Button } from '@/components/ui/Button'
import { StatusPill } from '@/components/ui/StatusPill'
import { Table, type Column } from '@/components/ui/Table'
import { formatMoney } from '@/lib/money'
import type { FundPool, PoolMovement, PoolRefund, PoolWithdrawal } from '../api/types'
import { rowsOf } from '../hooks/paging'
import { usePoolAccess } from '../hooks/useFinanceAccess'
import { usePoolMovements, usePoolRefunds, usePoolWithdrawals, useRefundMutations, useWithdrawalMutations } from '../hooks/usePools'
import { type Badge, movementLabels, refundBadges, withdrawalBadges } from '../model/enums'
import { costText } from '../model/fxViews'
import {
  confirmApproveWithdrawal,
  confirmConfirmRefund,
  confirmPayWithdrawal,
  confirmRejectRefund,
  confirmRejectWithdrawal,
  refundView,
  withdrawalView,
} from '../model/viewModels'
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

function Progress({ badge, detail, ownPart }: Readonly<{ badge: Badge; detail: string; ownPart: string | null }>) {
  return (
    <span className="block space-y-1">
      <StatusPill label={badge.label} tone={badge.tone} />
      <span className="block text-xs text-ink-soft">{detail}</span>
      {ownPart && <span className="block text-xs text-ink-soft">{ownPart}</span>}
    </span>
  )
}

/** A pool's withdrawals, refunds and ledger, newest first. */
export function PoolDetail({ pool }: Readonly<{ pool: FundPool }>) {
  const { personId, canAsk, canDecide, canManage } = usePoolAccess()
  const [isAsking, setIsAsking] = useState(false)
  const [refunded, setRefunded] = useState<PoolMovement | null>(null)
  const mutations = useWithdrawalMutations()
  const refunds = useRefundMutations(pool.id)
  const question = useQuestion(mutations.form)
  const refundQuestion = useQuestion(refunds.form)
  const withdrawals = usePoolWithdrawals(pool.id)
  const returns = usePoolRefunds(pool.id)
  const movements = usePoolMovements(pool.id)
  const isOpen = pool.archived_at === null
  const asked = rowsOf(withdrawals.data)
  const cameBack = rowsOf(returns.data)
  const moved = rowsOf(movements.data)
  const isBusy = refunds.form.busy || mutations.form.busy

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
              refundQuestion.say(null)
              setRefunded(m)
            },
          },
      ],
      isBusy,
    ),
  ]

  const withdrawalColumns: Column<PoolWithdrawal>[] = [
    { header: 'Withdrawal', accessor: (w) => named(w.purpose, w.reference || 'No reference') },
    { header: 'Amount', accessor: (w) => <Money minor={w.amount_minor} currency={w.currency} />, align: 'right' },
    {
      header: 'Progress',
      accessor: (w) => {
        const { detail, ownPart } = withdrawalView(w, personId)
        return <Progress badge={withdrawalBadges[w.status]} detail={detail} ownPart={ownPart} />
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
      isBusy,
    ),
  ]

  const refundColumns: Column<PoolRefund>[] = [
    { header: 'Came back from', accessor: (r) => named(refundView(r, personId).payment, r.reference || 'No reference') },
    { header: 'Amount', accessor: (r) => <Money minor={r.amount_minor} currency={r.currency} />, align: 'right' },
    {
      header: 'Progress',
      accessor: (r) => {
        const { detail, ownPart } = refundView(r, personId)
        return <Progress badge={refundBadges[r.status]} detail={detail} ownPart={ownPart} />
      },
    },
    ...stepsColumn(
      cameBack,
      (r) => {
        const view = refundView(r, personId)
        const amount = formatMoney(r.amount_minor, r.currency)
        return [
          canDecide &&
            view.canConfirm && {
              label: 'Confirm',
              run: refundQuestion.ask(confirmConfirmRefund(r), (_, saved) => refunds.confirm(r, saved), `${amount} is back in the pool.`),
            },
          canManage &&
            view.canReject && {
              label: 'Turn down',
              danger: true,
              run: refundQuestion.ask(confirmRejectRefund(r), (reason, saved) => refunds.reject(r, reason, saved), `The refund of ${amount} is turned down.`),
            },
        ]
      },
      isBusy,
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
        <h3 className="text-xs font-semibold text-ink">Refunds</h3>
        <QuietNote>Record a refund from its payment in the ledger. A second person confirms it before the money counts.</QuietNote>
        {refundQuestion.note}
        {returns.isError && !returns.data ? (
          <LoadFailure message={returns.error.message || 'The refunds could not be loaded.'} retry={() => returns.refetch()} busy={returns.isFetching} />
        ) : (
          <Table columns={refundColumns} rows={cameBack} rowKey={(r) => r.id} loading={returns.isPending} emptyMessage="No money has come back." />
        )}
        <LoadMore list={returns} what="refunds" />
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
            refundQuestion.say('The refund is recorded. Someone else has to confirm it.')
          }}
        />
      )}
      {/* An open form shows its identity check itself, so only one copy of it is on the page. */}
      {!isAsking && question.dialog}
      {!refunded && refundQuestion.dialog}
    </section>
  )
}
