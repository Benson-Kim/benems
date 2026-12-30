import { useState, type ReactNode } from 'react'
import { CalendarPlus } from 'lucide-react'
import { ConfirmActionDialog } from '@/components/records/ConfirmActionDialog'
import { FormDrawer } from '@/components/records/FormDrawer'
import { Loaded } from '@/components/records/Loaded'
import { ErrorNote, Field, SavedNote, TextField } from '@/components/records/parts'
import { Button } from '@/components/ui/Button'
import { DateField } from '@/components/ui/DateField'
import { Select } from '@/components/ui/Select'
import { TextArea } from '@/components/ui/TextArea'
import { TimeField } from '@/components/ui/TimeField'
import { orgTodayIso } from '@/lib/dates'
import type { SchoolWindow } from '../api/types'
import { useWindowMutations } from '../hooks/useWorkspaceMutations'
import { useCalendar, useSchoolSearch } from '../hooks/queries'
import { clashesWith, clockOf, entriesOf, instantOf, monthAfter, monthName, periodOf, timesOf } from '../model/calendar'
import { MAX_NOTE, MAX_TITLE, windowProblem } from '../model/validation'
import type { WindowState } from '../model/words'
import { SectionHeading } from './parts'
import { VisitCard } from './VisitCard'

interface VisitDrawerProps {
  schoolId: string
  workspaceId: string
  /** The visit to change; left out for a new one. */
  visit?: SchoolWindow
  onClose: () => void
  onSaved: (saved: SchoolWindow) => void
}

function VisitDrawer({ schoolId, workspaceId, visit, onClose, onSaved }: Readonly<VisitDrawerProps>) {
  const { form, plan, changeVisit } = useWindowMutations()
  const [title, setTitle] = useState(visit?.title ?? '')
  const [note, setNote] = useState(visit?.note ?? '')
  const start = visit && clockOf(visit.starts_at)
  const [day, setDay] = useState(start?.day ?? '')
  const [from, setFrom] = useState(start?.time ?? '09:00')
  const [to, setTo] = useState(visit ? clockOf(visit.ends_at).time : '12:00')
  const slot = { starts_at: instantOf(day, from), ends_at: instantOf(day, to) }
  const calendar = useCalendar(day ? schoolId : '', periodOf((day || orgTodayIso()).slice(0, 7)))
  const clashes = day && from && to && calendar.data ? clashesWith(slot, calendar.data, visit?.id) : []
  const submit = () => {
    const input = { workspace_id: workspaceId, title: title.trim(), note: note.trim(), ...slot }
    const problem = windowProblem(input)
    if (problem) return form.refuse(problem)
    if (visit) changeVisit(visit, { title: input.title, note: input.note, ...slot }, onSaved)
    else plan(schoolId, input, onSaved)
  }
  return (
    <FormDrawer
      title={visit ? 'Change the visit' : 'Plan a visit'}
      subtitle="Other committees see that the school is busy, and nothing about who is coming or why."
      submitLabel={visit ? 'Save' : 'Plan visit'}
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
      {day && day < orgTodayIso() && <Caution>This day has passed. Go on only to record a visit that took place.</Caution>}
      {clashes.length > 0 && <Caution>The school is already busy then: {clashes.map(({ visit: other, ...at }) => (other ? `${other.title}, ` : '') + timesOf(at)).join('; ')}. You can still go on.</Caution>}
      <Field label="Note (optional)">
        <TextArea rows={3} maxLength={MAX_NOTE} value={note} onChange={(e) => setNote(e.target.value)} />
      </Field>
    </FormDrawer>
  )
}

const Caution = ({ children }: Readonly<{ children: ReactNode }>) => (
  <p role="status" className="rounded-lg bg-warning/10 px-3 py-2 text-sm text-ink">
    {children}
  </p>
)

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

function OwnVisit({ visit, onChange }: Readonly<{ visit: SchoolWindow; onChange: () => void }>) {
  const { form, changeVisit } = useWindowMutations()
  const [isCancelling, setIsCancelling] = useState(false)
  const stop = () => {
    form.clear()
    setIsCancelling(false)
  }
  return (
    <>
      <div className="flex flex-wrap gap-2">
        {NEXT[visit.state].map(({ state, label }) => (
          <Button key={state} size="sm" disabled={form.busy} onClick={() => (state === 'cancelled' ? setIsCancelling(true) : changeVisit(visit, { state }, form.clear))}>
            {label}
          </Button>
        ))}
        {visit.state !== 'cancelled' && (
          <Button size="sm" disabled={form.busy} onClick={onChange}>
            Change
          </Button>
        )}
      </div>
      {!isCancelling && <ErrorNote message={form.error} />}
      <ConfirmActionDialog asking={isCancelling ? CANCELLING : null} form={form} onConfirm={() => changeVisit(visit, { state: 'cancelled' }, stop)} onClose={stop} />
      {form.modal}
    </>
  )
}

interface MonthProps {
  schoolId: string
  workspaceId: string | null
  month: string
  setMonth: (month: string) => void
  onChange: (visit: SchoolWindow) => void
}

function Month({ schoolId, workspaceId, month, setMonth, onChange }: Readonly<MonthProps>) {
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
                    <VisitCard visit={visit}>{visit.workspace_id === workspaceId && <OwnVisit visit={visit} onChange={() => onChange(visit)} />}</VisitCard>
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
  const [month, setMonth] = useState(() => orgTodayIso().slice(0, 7))
  const [editing, setEditing] = useState<SchoolWindow | 'new' | null>(null)
  const [note, setNote] = useState<string | null>(null)
  const edit = (what: SchoolWindow | 'new') => {
    setNote(null)
    setEditing(what)
  }
  const schools = useSchoolSearch(search)
  return (
    <section className="space-y-4">
      <SectionHeading title="School visits">
        {workspaceId && schoolId && (
          <Button size="sm" variant="primary" onClick={() => edit('new')}>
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
            setNote(null)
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
      <SavedNote message={note} />
      {schoolId && <Month key={schoolId} schoolId={schoolId} workspaceId={workspaceId} month={month} setMonth={setMonth} onChange={edit} />}
      {editing && workspaceId && (
        <VisitDrawer
          schoolId={schoolId}
          workspaceId={workspaceId}
          visit={editing === 'new' ? undefined : editing}
          onClose={() => setEditing(null)}
          onSaved={(saved) => {
            setEditing(null)
            setMonth(clockOf(saved.starts_at).day.slice(0, 7))
            setNote(`${saved.title} is ${editing === 'new' ? 'planned' : 'saved'}: ${timesOf(saved)}.`)
          }}
        />
      )}
    </section>
  )
}
