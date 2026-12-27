import { useState } from 'react'
import { FormDrawer } from '@/components/records/FormDrawer'
import { Loaded } from '@/components/records/Loaded'
import { Field, TextField } from '@/components/records/parts'
import { DateField } from '@/components/ui/DateField'
import { MoneyField } from '@/components/ui/MoneyField'
import { Select } from '@/components/ui/Select'
import { TextArea } from '@/components/ui/TextArea'
import { orgTodayIso } from '@/lib/dates'
import { currencies, toMinor, type Currency } from '@/lib/money'
import type { FundedProgramme } from '../api/types'
import { useProgrammeChoices } from '../hooks/queries'
import { useProgrammeMutations } from '../hooks/useDonorMutations'
import { MAX_TEXT, MAX_TITLE, milestoneProblem, programmeProblem } from '../model/validation'
import { PROGRAMME_KINDS, programmeKindWords, type ProgrammeKind } from '../model/words'

interface Props {
  donorId: string
  onClose: () => void
}

export function FundProgrammeDrawer({ donorId, onClose }: Readonly<Props>) {
  const { form, fund } = useProgrammeMutations(donorId)
  const [kind, setKind] = useState<ProgrammeKind>('programme_event')
  const [programmeId, setProgrammeId] = useState('')
  const [title, setTitle] = useState('')
  const [currency, setCurrency] = useState<Currency>('USD')
  const [amount, setAmount] = useState('')
  const [from, setFrom] = useState(() => orgTodayIso())
  const [until, setUntil] = useState('')
  const choices = useProgrammeChoices(kind)

  const submit = () => {
    const input = {
      programme_kind: kind,
      programme_id: programmeId,
      programme_public_title: title.trim(),
      currency,
      committed_minor: toMinor(amount) ?? 0,
      active_from: from,
      active_until: until || null,
    }
    const problem = programmeProblem(input)
    if (problem) return form.refuse(problem)
    fund(input, onClose)
  }

  return (
    <FormDrawer
      title="Add what they support"
      subtitle="The donor sees the title and the amount. Never name a person in the title."
      submitLabel="Add"
      form={form}
      onSubmit={submit}
      onClose={onClose}
    >
      <Field label="Kind">
        <Select
          value={kind}
          onChange={(value) => {
            setKind(value as ProgrammeKind)
            setProgrammeId('')
          }}
        >
          {PROGRAMME_KINDS.map((one) => (
            <option key={one} value={one}>
              {programmeKindWords[one]}
            </option>
          ))}
        </Select>
      </Field>
      <Loaded query={choices} what="The list to choose from">
        {({ items, has_more }) => (
          <Field label={`${programmeKindWords[kind]}${has_more ? ' (the newest ones)' : ''}`}>
            <Select value={programmeId} onChange={setProgrammeId}>
              <option value="">Choose one</option>
              {items.map((one) => (
                <option key={one.id} value={one.id}>
                  {one.name}
                </option>
              ))}
            </Select>
          </Field>
        )}
      </Loaded>
      <TextField label="Title the donor sees" value={title} maxLength={MAX_TITLE} onChange={setTitle} />
      <MoneyField label="Committed" currency={currency} currencies={currencies} onCurrency={setCurrency} amount={amount} onAmount={setAmount} />
      <Field label="Starts">
        <DateField value={from} onChange={setFrom} />
      </Field>
      <Field label="Ends (optional)">
        <DateField value={until} min={from || undefined} onChange={setUntil} />
      </Field>
    </FormDrawer>
  )
}

export function MilestoneDrawer({ donorId, programme, onClose }: Readonly<Props & { programme: FundedProgramme }>) {
  const { form, addMilestone } = useProgrammeMutations(donorId)
  const [title, setTitle] = useState('')
  const [summary, setSummary] = useState('')
  const [due, setDue] = useState('')
  const submit = () => {
    const input = { title: title.trim(), summary: summary.trim(), due_on: due || null, reached_on: null }
    const problem = milestoneProblem(input)
    if (problem) return form.refuse(problem)
    addMilestone(programme.id, input, onClose)
  }
  return (
    <FormDrawer
      title="Add a milestone"
      subtitle={`The donor reads this under ${programme.programme_public_title}. Never name or describe a person.`}
      submitLabel="Add milestone"
      form={form}
      onSubmit={submit}
      onClose={onClose}
    >
      <TextField label="What will be reached" value={title} maxLength={MAX_TITLE} onChange={setTitle} />
      <Field label="More about it (optional)">
        <TextArea rows={4} maxLength={MAX_TEXT} value={summary} onChange={(e) => setSummary(e.target.value)} />
      </Field>
      <Field label="Expected by (optional)">
        <DateField value={due} onChange={setDue} />
      </Field>
    </FormDrawer>
  )
}

export function EndFundingDrawer({ donorId, programme, onClose }: Readonly<Props & { programme: FundedProgramme }>) {
  const { form, end } = useProgrammeMutations(donorId)
  const [day, setDay] = useState(() => programme.active_until ?? orgTodayIso())
  return (
    <FormDrawer
      title="End this support"
      subtitle={`${programme.programme_public_title} stays on the donor's page with its last day.`}
      submitLabel="Set the last day"
      form={form}
      onSubmit={() => (day ? end(programme.id, day, onClose) : form.refuse('Choose the last day.'))}
      onClose={onClose}
    >
      <Field label="Last day">
        <DateField value={day} min={programme.active_from} onChange={setDay} />
      </Field>
    </FormDrawer>
  )
}
