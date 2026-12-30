import { useState } from 'react'
import { named } from '@/components/programme/cells'
import { MoneyField } from '@/components/ui/MoneyField'
import { SidePanel } from '@/components/ui/SidePanel'
import { Table, type Column } from '@/components/ui/Table'
import { formatDate } from '@/lib/dates'
import type { FxLot } from '../api/fxTypes'
import type { FundPool } from '../api/types'
import { rowsOf } from '../hooks/paging'
import { useFxLots } from '../hooks/useFx'
import { minorOf } from '../model/drafts'
import { FUNCTIONAL_CURRENCY, FxRefusedError } from '../model/fx'
import { lotOrigin, previewPayment, type PaymentPreview } from '../model/fxViews'
import { LedgerMoney } from './ledgerParts'
import { LoadFailure, LoadMore, QuietNote } from './parts'

function previewOf(lots: readonly FxLot[], typed: string): PaymentPreview | string | null {
  if (!minorOf(typed)) return null
  try {
    return previewPayment(lots, BigInt(minorOf(typed)))
  } catch (err) {
    if (err instanceof FxRefusedError) return err.message
    throw err
  }
}

/** What the money in one pool cost, oldest first, and what a payment of any size would take. */
export function FxLotDrawer({ pool, onClose }: Readonly<{ pool: FundPool; onClose: () => void }>) {
  const lots = useFxLots(pool.id)
  const [amount, setAmount] = useState('')
  const rows = rowsOf(lots.data)
  const isUntraced = lots.data !== undefined && rows.length === 0 && pool.balance_minor > 0
  // Without any lots loaded, a shortage could not be told from money whose cost is unknown.
  const preview = lots.data && !isUntraced ? previewOf(rows, amount) : null
  const shown = typeof preview === 'object' ? preview : null
  const needsMore = typeof preview === 'string' && lots.hasNextPage

  const columns: Column<FxLot>[] = [
    { header: 'Came in', accessor: (lot) => named(formatDate(lot.acquired_on), lotOrigin(lot)) },
    { header: 'Left', align: 'right', accessor: (lot) => <LedgerMoney minor={lot.remaining_lot_minor} currency={lot.currency} /> },
    {
      header: 'Cost of what is left',
      align: 'right',
      accessor: (lot) => (
        <span className="block">
          <LedgerMoney minor={lot.remaining_origin_basis_minor} currency={lot.origin_currency} />
          {lot.origin_currency !== FUNCTIONAL_CURRENCY && (
            <span className="block text-ink-soft">
              <LedgerMoney minor={lot.remaining_functional_kes_minor} currency={FUNCTIONAL_CURRENCY} />
            </span>
          )}
        </span>
      ),
    },
    ...(shown
      ? [
          {
            header: 'This payment takes',
            align: 'right' as const,
            accessor: (lot: FxLot) => {
              const part = shown.parts.get(lot.id)
              return part ? <LedgerMoney minor={part.taken.lotMinor} currency={lot.currency} /> : null
            },
          },
        ]
      : []),
  ]

  return (
    <SidePanel open onClose={onClose} title={`Cost of ${pool.name}`} subtitle="The oldest money is spent first, and takes its cost with it." width="max-w-2xl">
      <div className="space-y-4">
        <MoneyField label="Try a payment" currency={pool.currency} currencies={[pool.currency]} onCurrency={() => undefined} amount={amount} onAmount={setAmount} />
        <div role="status" className="text-sm text-ink">
          {needsMore && 'Show more below to see what a payment of this size would take.'}
          {typeof preview === 'string' && !needsMore && preview}
          {isUntraced && minorOf(amount) > 0 && 'The cost of this payment is known once money next moves in this pool.'}
          {shown && (
            <>
              {'It would cost '}
              {shown.costs.map(({ currency, originMinor }, place) => (
                <span key={currency}>
                  {place > 0 && ' and '}
                  <LedgerMoney minor={originMinor} currency={currency} />
                </span>
              ))}
              {shown.costs.some(({ currency }) => currency !== FUNCTIONAL_CURRENCY) && (
                <>
                  {', worth '}
                  <LedgerMoney minor={shown.functionalMinor} currency={FUNCTIONAL_CURRENCY} />
                </>
              )}
              .
            </>
          )}
        </div>
        {lots.isError && !lots.data ? (
          <LoadFailure message={lots.error.message || 'What the money cost could not be loaded.'} retry={() => lots.refetch()} busy={lots.isFetching} />
        ) : (
          <Table columns={columns} rows={rows} rowKey={(lot) => lot.id} loading={lots.isPending} emptyMessage={isUntraced ? 'The cost of this money is not known yet.' : 'No money left in this pool.'} />
        )}
        {isUntraced && (
          <QuietNote>This pool held money before its cost was kept. Its cost is set when money next moves in it, at the rate of that day.</QuietNote>
        )}
        <LoadMore list={lots} what="of this money" />
      </div>
    </SidePanel>
  )
}
