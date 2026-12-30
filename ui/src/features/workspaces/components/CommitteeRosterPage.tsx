import { useState } from 'react'
import { UserPlus } from 'lucide-react'
import { ConfirmActionDialog } from '@/components/records/ConfirmActionDialog'
import { FormDrawer } from '@/components/records/FormDrawer'
import { Loaded } from '@/components/records/Loaded'
import { Field, TextField } from '@/components/records/parts'
import { Button } from '@/components/ui/Button'
import { DateField } from '@/components/ui/DateField'
import { RowAction } from '@/components/ui/RecordActions'
import { Select } from '@/components/ui/Select'
import { Table, type Column } from '@/components/ui/Table'
import { formatDate } from '@/lib/dates'
import type { Member } from '../api/types'
import { useMemberMutations } from '../hooks/useWorkspaceMutations'
import { useRoster } from '../hooks/queries'
import { instantOf } from '../model/calendar'
import { MAX_NOTE, memberProblem } from '../model/validation'
import { OFFICES, removalConsequence, wordsOf, type Office } from '../model/words'
import { SectionHeading } from './parts'

function AppointDrawer({ workspaceId, onClose }: Readonly<{ workspaceId: string; onClose: () => void }>) {
  const { form, appoint } = useMemberMutations(workspaceId)
  const [person, setPerson] = useState('')
  const [office, setOffice] = useState<Office>('member')
  const [until, setUntil] = useState('')
  const [note, setNote] = useState('')

  const submit = () => {
    const input = { user_id: person.trim(), office, valid_until: instantOf(until, '23:59') || null, note: note.trim() }
    const problem = memberProblem(input)
    if (problem) return form.refuse(problem)
    appoint(input, onClose)
  }
  return (
    <FormDrawer
      title="Appoint someone"
      subtitle="They get access to this committee at once, and to nothing else."
      submitLabel="Appoint"
      form={form}
      onSubmit={submit}
      onClose={onClose}
    >
      <TextField label="Account id" value={person} maxLength={36} onChange={setPerson} />
      <p className="text-sm text-ink">
        If this person was invited to the committee before, the seat replaces that access as a whole. A later end date, a higher level of records and
        access to its working groups that came with the invitation are lost.
      </p>
      <Field label="Office">
        <Select value={office} onChange={(value) => setOffice(value as Office)}>
          {OFFICES.map((one) => (
            <option key={one} value={one}>
              {wordsOf(one)}
            </option>
          ))}
        </Select>
      </Field>
      <Field label="Until (optional)">
        <DateField value={until} onChange={setUntil} />
      </Field>
      <TextField label="Note (optional)" value={note} maxLength={MAX_NOTE} onChange={setNote} />
    </FormDrawer>
  )
}

const columns: Column<Member>[] = [
  { header: 'Name', accessor: (m) => m.name ?? <span className="text-ink-soft">Name not shown</span>, sortValue: (m) => m.name },
  { header: 'Office', accessor: (m) => wordsOf(m.office), sortValue: (m) => OFFICES.indexOf(m.office) },
  { header: 'Votes', accessor: (m) => (m.voting_member ? 'Yes' : 'No') },
  { header: 'Since', accessor: (m) => formatDate(m.created_at) },
  { header: 'Until', accessor: (m) => (m.valid_until ? formatDate(m.valid_until) : 'No end date') },
]

interface Props {
  workspaceId: string
  canAppoint: boolean
  canRemove: boolean
  isAccessAdministrator: boolean
  /** Nobody ends their own seat, so their own row offers nothing. */
  accountId: string
}

export function CommitteeRosterPage({ workspaceId, canAppoint, canRemove, isAccessAdministrator, accountId }: Readonly<Props>) {
  const roster = useRoster(workspaceId)
  const { form, remove } = useMemberMutations(workspaceId)
  const [isAppointing, setIsAppointing] = useState(false)
  const [leaving, setLeaving] = useState<Member | null>(null)
  const stop = () => {
    form.clear()
    setLeaving(null)
  }
  const actions: Column<Member> = {
    header: 'Actions',
    align: 'right',
    accessor: (m) => (m.user_id === accountId ? null : <RowAction label="Remove" danger onClick={() => setLeaving(m)} />),
  }
  return (
    <section className="space-y-4">
      <SectionHeading title="Members">
        {canAppoint && (
          <Button size="sm" variant="primary" onClick={() => setIsAppointing(true)}>
            <UserPlus className="size-4" aria-hidden="true" />
            Appoint someone
          </Button>
        )}
      </SectionHeading>
      <Loaded query={roster} what="The members">
        {({ items, others_with_access: others }) => (
          <>
            <Table columns={canRemove ? [...columns, actions] : columns} rows={items} rowKey={(m) => m.id} emptyMessage="Nobody sits on this committee yet." />
            {others > 0 && (
              <p className="text-sm text-ink-soft">
                {others === 1 ? 'One other person can' : `${others} other people can`} open this committee without sitting on it.
              </p>
            )}
          </>
        )}
      </Loaded>
      {isAppointing && <AppointDrawer workspaceId={workspaceId} onClose={() => setIsAppointing(false)} />}
      <ConfirmActionDialog
        asking={
          leaving && {
            title: `Remove ${leaving.name ?? 'this person'}?`,
            consequence: removalConsequence(isAccessAdministrator),
            confirm: 'Remove',
            permanent: true,
            needsReason: true,
          }
        }
        form={form}
        onConfirm={(reason) => leaving && remove(leaving, reason, stop)}
        onClose={stop}
      />
      {form.modal}
    </section>
  )
}
