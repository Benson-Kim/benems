import { useState } from 'react'
import { Button } from '@/components/ui/Button'
import { RowAction } from '@/components/ui/RecordActions'
import { Table, type Column } from '@/components/ui/Table'
import type { Participation, ProgrammeEvent } from '../api/types'
import { useParticipants } from '../hooks/queries'
import { label } from '../model/enums'
import { EVENT_WORDS, loadFailure } from '../model/errors'
import { canChange, canRecord } from '../model/viewModels'
import { ParticipantDrawer } from './ParticipantDrawer'
import { CodePill, LoadFailure, LoadMore, SavedNote, SectionHeading } from './parts'

const columns: Column<Participation>[] = [
  { header: 'Member', accessor: (p) => <span className="font-medium">{p.member_name}</span> },
  { header: 'Group', accessor: (p) => label(p.group) },
  { header: 'RSVP', accessor: (p) => <CodePill code={p.rsvp} /> },
  { header: 'Attendance', accessor: (p) => <CodePill code={p.attendance} /> },
]

export function PeopleSection({ event, title = 'People' }: Readonly<{ event: ProgrammeEvent; title?: string }>) {
  const { list, rows } = useParticipants(event.id)
  const [note, setNote] = useState<string | null>(null)
  const [openId, setOpenId] = useState<string | null>(null)
  const isAdding = openId === 'new'
  const person = rows.find((row) => row.id === openId) ?? null
  const mayChange = canChange(event)
  const actions: Column<Participation> = { header: 'Actions', accessor: (p) => <RowAction label="Edit" onClick={() => setOpenId(p.id)} /> }

  return (
    <section aria-label={title} className="space-y-4">
      <SectionHeading title={title}>{mayChange && <Button onClick={() => setOpenId('new')}>Add person</Button>}</SectionHeading>
      <SavedNote message={note} />
      {list.isError ? (
        <LoadFailure message={loadFailure(list.error, 'The people taking part', EVENT_WORDS)} retry={list.refetch} busy={list.isFetching} />
      ) : (
        <>
          <Table
            columns={mayChange || canRecord(event) ? [...columns, actions] : columns}
            rows={rows}
            rowKey={(p) => p.id}
            loading={list.isPending}
            emptyMessage="Nobody has been added yet."
          />
          <LoadMore list={list} what="people" />
        </>
      )}
      {(isAdding || person) && (
        <ParticipantDrawer
          key={openId}
          event={event}
          person={person}
          onClose={() => setOpenId(null)}
          onSaved={(saved) => {
            setOpenId(null)
            setNote(`${saved.member_name} is saved.`)
          }}
        />
      )}
    </section>
  )
}
