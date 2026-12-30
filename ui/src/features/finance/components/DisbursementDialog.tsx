import { useState } from 'react'
import { Button } from '@/components/ui/Button'
import { Modal } from '@/components/ui/Modal'
import { Select } from '@/components/ui/Select'
import { inputClass } from '@/lib/formStyles'
import { formatMoney } from '@/lib/money'
import type { Allocation } from '../api/types'
import { rowsOf } from '../hooks/paging'
import type { useAllocationMutations } from '../hooks/useAllocations'
import { usePools } from '../hooks/usePools'
import { freeIn, holdsText } from '../model/pools'
import { MAX_REFERENCE } from '../model/validation'
import { ErrorNote, Field, LoadFailure, LoadMore } from './parts'

interface Props {
  /** The allocation as it was when paying was chosen: that version is the one the payment names. */
  allocation: Allocation
  /** Held by the page, so closing and reopening this after a lost answer retries the same payment instead of paying twice. */
  mutations: Pick<ReturnType<typeof useAllocationMutations>, 'form' | 'pay'>
  onClose: () => void
  onPaid: () => void
}

export function DisbursementDialog({ allocation, mutations, onClose, onPaid }: Readonly<Props>) {
  const { form, pay } = mutations
  const [poolId, setPoolId] = useState('')
  const [reference, setReference] = useState('')
  const pools = usePools({ archived: false, enabled: true })
  const amount = formatMoney(allocation.amount_minor, allocation.currency)
  const usable = rowsOf(pools.data).filter((p) => p.currency === allocation.currency)
  const pool = usable.find((p) => p.id === poolId)
  const isShort = pool !== undefined && pool.balance_minor < allocation.amount_minor
  const needsReserved = pool !== undefined && !isShort && freeIn(pool) < allocation.amount_minor

  const confirm = () => {
    if (!pool) return form.refuse('Choose the fund pool this is paid from.')
    pay(allocation, { fund_pool_id: pool.id, reference: reference.trim() }, onPaid)
  }

  return (
    <Modal
      open
      onClose={() => !form.busy && onClose()}
      title={`Pay ${amount}?`}
      size="sm"
      footer={
        <>
          <Button disabled={form.busy} onClick={onClose}>
            {form.isOutdated ? 'Close' : 'Go back'}
          </Button>
          <Button variant="danger" disabled={form.busy || form.isOutdated || isShort} onClick={confirm}>
            {form.busy ? 'Paying…' : 'Pay for good'}
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <p className="text-sm text-ink">
          {amount} for {allocation.recipient.name} leaves the pool you choose. The ledger keeps the payment for good and this allocation can never change again, so it
          cannot be undone.
        </p>
        <fieldset disabled={form.busy} className="space-y-4">
          <Field label="Pay from">
            <Select value={poolId} onChange={setPoolId} placeholder={pools.isPending ? 'Loading…' : 'Choose a fund pool'}>
              {usable.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}, {holdsText(p)}
                </option>
              ))}
            </Select>
          </Field>
          <LoadMore list={pools} what="pools" />
          {pools.isError && !pools.isFetchNextPageError && <LoadFailure message="The fund pools could not be loaded." retry={() => pools.refetch()} busy={pools.isFetching} />}
          {pools.isSuccess && usable.length === 0 && !pools.hasNextPage && <p className="text-sm text-ink-soft">No open pool holds {allocation.currency}.</p>}
          {isShort && (
            <p role="status" className="text-sm text-danger">
              This pool holds {formatMoney(pool.balance_minor, pool.currency)}, which is not enough.
            </p>
          )}
          {needsReserved && (
            <p role="status" className="text-sm text-ink-soft">
              Only {formatMoney(freeIn(pool), pool.currency)} of this pool is not reserved. The payment goes through only if the rest was reserved for this allocation.
            </p>
          )}
          <Field label="Payment reference, if there is one">
            <input className={inputClass} value={reference} maxLength={MAX_REFERENCE} onChange={(e) => setReference(e.target.value)} />
          </Field>
        </fieldset>
        <ErrorNote message={form.error} />
      </div>
    </Modal>
  )
}
