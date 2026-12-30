import { useState } from 'react'
import { named } from '@/components/programme/cells'
import { DateField } from '@/components/ui/DateField'
import { Table, type Column } from '@/components/ui/Table'
import { orgTodayIso } from '@/lib/dates'
import type { TrialBalanceRow } from '../api/ledgerTypes'
import { useTrialBalance } from '../hooks/useLedger'
import { FUNCTIONAL_CURRENCY } from '../model/fx'
import { heldOn, moneyText } from '../model/ledger'
import { LedgerMoney } from './ledgerParts'
import { Field, LoadFailure, QuietNote } from './parts'

const columns: Column<TrialBalanceRow>[] = [
  { header: 'Account', accessor: (r) => named(r.account_name, r.account_code) },
  { header: 'Debits', accessor: (r) => <LedgerMoney minor={r.debit_minor} currency={r.currency} />, align: 'right' },
  { header: 'Credits', accessor: (r) => <LedgerMoney minor={r.credit_minor} currency={r.currency} />, align: 'right' },
  { header: 'Holds', accessor: (r) => <LedgerMoney minor={heldOn(r.normal_balance, r.debit_minor, r.credit_minor)} currency={r.currency} />, align: 'right' },
  {
    header: `Holds in ${FUNCTIONAL_CURRENCY}`,
    accessor: (r) => <LedgerMoney minor={heldOn(r.normal_balance, r.functional_debit_minor, r.functional_credit_minor)} currency={FUNCTIONAL_CURRENCY} />,
    align: 'right',
  },
]

/** What every account holds at the end of a day. */
export function TrialBalanceSheet() {
  const today = orgTodayIso()
  const [day, setDay] = useState(today)
  const found = useTrialBalance(day || today)
  const { data } = found
  return (
    <div className="space-y-4">
      <div className="max-w-56">
        <Field label="Up to and on">
          <DateField value={day} onChange={setDay} label="Up to and on" />
        </Field>
      </div>
      {found.isError && !data ? (
        <LoadFailure message={found.error.message || 'The trial balance could not be loaded.'} retry={() => found.refetch()} busy={found.isFetching} />
      ) : (
        <Table columns={columns} rows={data?.rows ?? []} rowKey={(r) => `${r.account_id} ${r.currency}`} loading={found.isPending} emptyMessage="Nothing was posted up to this day." />
      )}
      {data && data.rows.length > 0 && (
        <p role="status" className="text-sm font-medium text-ink tabular-nums">
          Debits {moneyText(BigInt(data.functional_debit_minor), data.functional_currency)}, credits {moneyText(BigInt(data.functional_credit_minor), data.functional_currency)}
        </p>
      )}
      {data && (
        <QuietNote>
          {data.leaves_out_sealed
            ? 'Any entries sealed for safeguarding are left out, on every day.'
            : 'These sums include any entries sealed for safeguarding. People who are not cleared for those see sums without them.'}
        </QuietNote>
      )}
    </div>
  )
}
