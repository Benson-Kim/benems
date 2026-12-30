import { useEffect, useRef, type ReactNode } from 'react'
import { named } from '@/components/programme/cells'
import { Table, type Column } from '@/components/ui/Table'
import type { Currency } from '@/lib/money'
import type { EntryLine } from '../api/ledgerTypes'
import { moneyText } from '../model/ledger'

export function LedgerMoney({ minor, currency }: Readonly<{ minor: number | string | bigint; currency: Currency }>) {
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

/**
 * The lines of the row that was asked about. It opens below a list that can be long, so it takes the focus: without
 * that nobody who cannot see it would know it is there. Give it a key for each row.
 */
export function LinesPanel({ title, lines, children }: Readonly<{ title: string; lines: readonly EntryLine[]; children?: ReactNode }>) {
  const panel = useRef<HTMLElement>(null)
  useEffect(() => panel.current?.focus(), [])
  return (
    <section ref={panel} tabIndex={-1} aria-label={`Lines of ${title}`} className="space-y-2 rounded-lg border border-line p-4">
      <h2 className="text-sm font-semibold text-ink">{title}</h2>
      <EntryLines lines={lines} />
      {children}
    </section>
  )
}
