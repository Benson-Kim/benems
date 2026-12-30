import { useState } from 'react'
import { FormDrawer } from '@/components/records/FormDrawer'
import { Field, TextField } from '@/components/records/parts'
import { DateField } from '@/components/ui/DateField'
import { Select } from '@/components/ui/Select'
import { useMemberMutations } from '../hooks/useWorkspaceMutations'
import { instantOf } from '../model/calendar'
import { MAX_NOTE, memberProblem } from '../model/validation'
import { EARLIER_ACCESS, OFFICES, wordsOf, type Office } from '../model/words'

export function AppointDrawer({ workspaceId, onClose }: Readonly<{ workspaceId: string; onClose: () => void }>) {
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
      <ul className="list-disc space-y-1 pl-5 text-sm text-ink">
        {EARLIER_ACCESS.map((line) => (
          <li key={line}>{line}</li>
        ))}
      </ul>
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
