import { useState } from 'react'
import { unknown } from '@/components/programme/cells'
import { Button } from '@/components/ui/Button'
import { RowAction } from '@/components/ui/RecordActions'
import { StatusPill } from '@/components/ui/StatusPill'
import { Table, type Column } from '@/components/ui/Table'
import type { LogisticsItem, ProgrammeEvent } from '../api/types'
import { useLogistics } from '../hooks/queries'
import { label } from '../model/enums'
import { EVENT_WORDS, loadFailure } from '../model/errors'
import { canChange, isShort, quantityOf } from '../model/viewModels'
import { LogisticsDrawer } from './LogisticsDrawer'
import { CodePill, LoadFailure, LoadMore, SavedNote, SectionHeading } from './parts'

const columns: Column<LogisticsItem>[] = [
  { header: 'Item', accessor: (l) => <span className="font-medium">{l.label}</span> },
  { header: 'Category', accessor: (l) => label(l.category) },
  { header: 'Needed', align: 'right', accessor: (l) => quantityOf(l.required_quantity, l.unit) ?? unknown() },
  { header: 'Confirmed', align: 'right', accessor: (l) => quantityOf(l.confirmed_quantity, l.unit) ?? unknown() },
  { header: 'Responsible', accessor: (l) => l.responsible_name || unknown('Nobody yet') },
  {
    header: 'State',
    accessor: (l) => (
      <span className="flex flex-wrap gap-1">
        <CodePill code={l.state} />
        {isShort(l) && <StatusPill label="Short" tone="bg-warning/10 text-warning" />}
      </span>
    ),
  },
]

export function LogisticsSection({ event }: Readonly<{ event: ProgrammeEvent }>) {
  const { list, rows } = useLogistics(event.id)
  const [note, setNote] = useState<string | null>(null)
  const [openId, setOpenId] = useState<string | null>(null)
  const item = rows.find((row) => row.id === openId) ?? null
  const mayChange = canChange(event)
  const actions: Column<LogisticsItem> = { header: 'Actions', accessor: (l) => <RowAction label="Edit" onClick={() => setOpenId(l.id)} /> }

  return (
    <section aria-label="Logistics" className="space-y-4">
      <SectionHeading title="Logistics">{mayChange && <Button onClick={() => setOpenId('new')}>Add item</Button>}</SectionHeading>
      <SavedNote message={note} />
      {list.isError ? (
        <LoadFailure message={loadFailure(list.error, 'The logistics', EVENT_WORDS)} retry={list.refetch} busy={list.isFetching} />
      ) : (
        <>
          <Table columns={mayChange ? [...columns, actions] : columns} rows={rows} rowKey={(l) => l.id} loading={list.isPending} emptyMessage="Nothing is arranged yet." />
          <LoadMore list={list} what="items" />
        </>
      )}
      {(openId === 'new' || item) && (
        <LogisticsDrawer
          key={openId}
          event={event}
          item={item}
          onClose={() => setOpenId(null)}
          onSaved={(saved) => {
            setOpenId(null)
            setNote(`${saved.label} is saved.`)
          }}
        />
      )}
    </section>
  )
}
