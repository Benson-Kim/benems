import { named } from '@/components/programme/cells'
import { Table, type Column } from '@/components/ui/Table'
import type { Currency } from '@/lib/money'
import type { EntryLine } from '../api/ledgerTypes'
import { moneyText } from '../model/ledger'

export function LedgerMoney({ minor, currency }: Readonly<{ minor: number | bigint; currency: Currency }>) {
  return <span className="whitespace-nowrap tabular-nums">{moneyText(BigInt(minor), currency)}</span>
}

const side = (header: string, amountOf: (line: EntryLine) => number): Column<EntryLine> => ({
  header,
  accessor: (line) => (amountOf(line) > 0 ? <LedgerMoney minor={amountOf(line)} currency={line.currency} /> : null),
  align: 'right',
})

const columns: Column<EntryLine>[] = [
  { header: 'Account', accessor: (line) => named(line.account_name, line.account_code) },
  side('Debit', (line) => line.debit_minor),
  side('Credit', (line) => line.credit_minor),
]

/** The lines of one entry. An account may be on several of them, so each is known by its place. */
export function EntryLines({ lines }: Readonly<{ lines: readonly EntryLine[] }>) {
  const placed = lines.map((line, place) => ({ ...line, place }))
  return <Table columns={columns as Column<(typeof placed)[number]>[]} rows={placed} rowKey={(line) => line.place} emptyMessage="No lines." />
}
