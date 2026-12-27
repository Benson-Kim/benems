import { useState } from 'react'
import { CalendarPlus } from 'lucide-react'
import { ConfirmActionDialog } from '@/components/records/ConfirmActionDialog'
import { FormDrawer } from '@/components/records/FormDrawer'
import { Loaded } from '@/components/records/Loaded'
import { ErrorNote, Field, TextField } from '@/components/records/parts'
import { Button } from '@/components/ui/Button'
import { DateField } from '@/components/ui/DateField'
import { Select } from '@/components/ui/Select'
import { TextArea } from '@/components/ui/TextArea'
import { TimeField } from '@/components/ui/TimeField'
import { orgTodayIso } from '@/lib/dates'
import type { SchoolWindow } from '../api/types'
import { useWindowMutations } from '../hooks/useWorkspaceMutations'
import { useCalendar, useSchoolSearch } from '../hooks/queries'
import { entriesOf, instantOf, monthAfter, monthName, periodOf, timesOf } from '../model/calendar'
import { MAX_NOTE, MAX_TITLE, windowProblem } from '../model/validation'
import type { WindowState } from '../model/words'
import { SectionHeading } from './parts'
import { VisitCard } from './VisitCard'

interface PlanProps {
  schoolId: string
  workspaceId: string
  onClose: () => void
}

function PlanDrawer({ schoolId, workspaceId, onClose }: Readonly<PlanProps>) {
  const { form, plan } = useWindowMutations()
  const [title, setTitle] = useState('')
  const [note, setNote] = useState('')
  const [day, setDay] = useState('')
  const [from, setFrom] = useState('09:00')
  const [to, setTo] = useState('12:00')
  const submit = () => {
    const input = { workspace_id: workspaceId, title: title.trim(), note: note.trim(), starts_at: instantOf(day, from), ends_at: instantOf(day, to) }
    const problem = windowProblem(input)
    if (problem) return form.refuse(problem)
    plan(schoolId, input, onClose)
  }
  return (
    <FormDrawer
      title="Plan a visit"
      subtitle="Other committees see that the school is busy, and nothing about who is coming or why."
      submitLabel="Plan visit"
      form={form}
      onSubmit={submit}
      onClose={onClose}
    >
      <TextField label="What it is for" value={title} maxLength={MAX_TITLE} onChange={setTitle} />
      <Field label="Day">
        <DateField value={day} onChange={setDay} />
      </Field>
      <div className="grid grid-cols-2 gap-3">
        <Field label="From">
          <TimeField value={from} onChange={setFrom} />
        </Field>
        <Field label="To">
          <TimeField value={to} onChange={setTo} />
        </Field>
      </div>
      <Field label="Note (optional)">
        <TextArea rows={3} maxLength={MAX_NOTE} value={note} onChange={(e) => setNote(e.target.value)} />
      </Field>
    </FormDrawer>
  )
}

const NEXT: Record<WindowState, readonly { state: WindowState; label: string }[]> = {
  planned: [
    { state: 'confirmed', label: 'Confirm' },
    { state: 'cancelled', label: 'Cancel visit' },
  ],
  confirmed: [{ state: 'cancelled', label: 'Cancel visit' }],
  cancelled: [],
}

const CANCELLING = {
  title: 'Cancel this visit?',
  consequence: 'The school is shown as free again. A cancelled visit cannot be brought back, so you would plan a new one.',
  confirm: 'Cancel visit',
  permanent: true,
}

function OwnVisit({ visit }: Readonly<{ visit: SchoolWindow }>) {
  const { form, setState } = useWindowMutations()
  const [isCancelling, setIsCancelling] = useState(false)
  const stop = () => {
    form.clear()
    setIsCancelling(false)
  }
  return (
    <>
      <div className="flex flex-wrap gap-2">
        {NEXT[visit.state].map(({ state, label }) => (
          <Button key={state} size="sm" disabled={form.busy} onClick={() => (state === 'cancelled' ? setIsCancelling(true) : setState(visit, state, form.clear))}>
            {label}
          </Button>
        ))}
      </div>
      {!isCancelling && <ErrorNote message={form.error} />}
      <ConfirmActionDialog asking={isCancelling ? CANCELLING : null} form={form} onConfirm={() => setState(visit, 'cancelled', stop)} onClose={stop} />
      {form.modal}
    </>
  )
}

function Month({ schoolId, workspaceId }: Readonly<{ schoolId: string; workspaceId: string | null }>) {
  const [month, setMonth] = useState(() => orgTodayIso().slice(0, 7))
  const calendar = useCalendar(schoolId, periodOf(month))
  return (
    <div className="space-y-3">
      <div className="flex items-center gap-3">
        <Button size="sm" onClick={() => setMonth(monthAfter(month, -1))}>
          Previous month
        </Button>
        <p className="text-sm font-medium text-ink" aria-live="polite">
          {monthName(month)}
        </p>
        <Button size="sm" onClick={() => setMonth(monthAfter(month, 1))}>
          Next month
        </Button>
      </div>
      <Loaded query={calendar} what="The calendar">
        {(found) => {
          const entries = entriesOf(found)
          if (entries.length === 0) return <p className="text-sm text-ink-soft">Nothing is planned at this school in {monthName(month)}.</p>
          return (
            <ul className="space-y-3">
              {entries.map(({ key, visit, ...slot }) => (
                <li key={key}>
                  {visit ? (
                    <VisitCard visit={visit}>{visit.workspace_id === workspaceId && <OwnVisit visit={visit} />}</VisitCard>
                  ) : (
                    <p className="rounded-xl border border-dashed border-line px-4 py-3 text-sm text-ink-soft">Busy, {timesOf(slot)}</p>
                  )}
                </li>
              ))}
            </ul>
          )
        }}
      </Loaded>
    </div>
  )
}

/** One school's month. Without a committee to plan for, it is read only. */
export function SchoolCoordinationCalendar({ workspaceId }: Readonly<{ workspaceId: string | null }>) {
  const [search, setSearch] = useState('')
  const [schoolId, setSchoolId] = useState('')
  const [isPlanning, setIsPlanning] = useState(false)
  const schools = useSchoolSearch(search)
  return (
    <section className="space-y-4">
      <SectionHeading title="School visits">
        {workspaceId && schoolId && (
          <Button size="sm" variant="primary" onClick={() => setIsPlanning(true)}>
            <CalendarPlus className="size-4" aria-hidden="true" />
            Plan a visit
          </Button>
        )}
      </SectionHeading>
      <div className="grid gap-3 sm:grid-cols-2">
        <TextField
          label="Find a school"
          value={search}
          maxLength={100}
          onChange={(text) => {
            setSearch(text)
            setSchoolId('')
          }}
        />
        <Field label="School">
          <Select value={schoolId} onChange={setSchoolId}>
            <option value="">{schools.isPending ? 'Loading…' : 'Choose a school'}</option>
            {schools.data?.items.map((school) => (
              <option key={school.id} value={school.id}>
                {school.name}
              </option>
            ))}
          </Select>
        </Field>
      </div>
      {schools.isError && <ErrorNote message="The schools could not be loaded. Try again shortly." />}
      {schools.data?.has_more && <p className="text-xs text-ink-soft">More schools match. Type more of the name to narrow the list.</p>}
      {schoolId && <Month key={schoolId} schoolId={schoolId} workspaceId={workspaceId} />}
      {isPlanning && workspaceId && <PlanDrawer schoolId={schoolId} workspaceId={workspaceId} onClose={() => setIsPlanning(false)} />}
    </section>
  )
}
