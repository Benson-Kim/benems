import { useState } from 'react'
import { Select } from '@/components/ui/Select'
import { Switch } from '@/components/ui/Toggles'
import { MemberSearch, MemberSelect, useMemberChoices } from '@/features/teams'
import type { AssignmentInput, ProgrammeEvent, RetreatDay, RetreatSession, VolunteerAssignment } from '../api/types'
import { useVolunteerMutations } from '../hooks/useEventPartMutations'
import { VOLUNTEER_ROLES } from '../model/enums'
import { momentOf } from '../model/schedule'
import { assignmentProblem, DEFAULT_BUFFER_MINUTES } from '../model/validation'
import { datesOf, timesOf } from '../model/viewModels'
import { FormDrawer } from './FormDrawer'
import { CodeSelect, CountField, DateInput, Field, TimeInput } from './parts'

interface Props {
  event: ProgrammeEvent
  /** The parts of a retreat a volunteer can be booked for. Empty for any other event. */
  days?: readonly RetreatDay[]
  sessions?: readonly RetreatSession[]
  onClose: () => void
  onSaved: (saved: VolunteerAssignment) => void
}

interface Period {
  fromDate: string | null
  fromTime: string | null
  untilDate: string | null
  untilTime: string | null
}

const NONE: Period = { fromDate: null, fromTime: null, untilDate: null, untilTime: null }

export function VolunteerAssignmentDrawer({ event, days = [], sessions = [], onClose, onSaved }: Readonly<Props>) {
  const { form, propose } = useVolunteerMutations()
  const choices = useMemberChoices()
  const [place, setPlace] = useState('')
  const [period, setPeriod] = useState<Period>({ ...NONE, fromDate: event.starts_on, untilDate: event.ends_on ?? event.starts_on })
  const [draft, setDraft] = useState<Pick<AssignmentInput, 'member_id' | 'role' | 'exclusive'> & { before: number | null; after: number | null }>({
    member_id: '',
    role: event.type === 'RETREAT' ? 'FACILITATOR' : 'TRIP_MEMBER',
    exclusive: event.type === 'RETREAT',
    before: DEFAULT_BUFFER_MINUTES,
    after: DEFAULT_BUFFER_MINUTES,
  })
  const set = (change: Partial<typeof draft>) => setDraft((current) => ({ ...current, ...change }))
  const setTimes = (change: Partial<Period>) => setPeriod((current) => ({ ...current, ...change }))
  const session = sessions.find((one) => one.id === place) ?? null
  const day = days.find((one) => one.id === place) ?? null

  const choosePlace = (id: string) => {
    setPlace(id)
    const chosen = days.find((one) => one.id === id)
    if (chosen) setTimes({ fromDate: chosen.local_date, untilDate: chosen.local_date })
  }

  const submit = () => {
    const input: AssignmentInput = {
      member_id: draft.member_id,
      role: draft.role,
      exclusive: draft.exclusive,
      day_id: session?.day.id ?? day?.id ?? null,
      session_id: session?.id ?? null,
      starts_at: session ? null : momentOf(period.fromDate ?? '', period.fromTime ?? ''),
      ends_at: session ? null : momentOf(period.untilDate ?? '', period.untilTime ?? ''),
      buffer_before: draft.before ?? 0,
      buffer_after: draft.after ?? 0,
    }
    const problem = assignmentProblem(input)
    if (problem) return form.refuse(problem)
    propose(event.id, input, onSaved)
  }

  return (
    <FormDrawer
      title="Propose a volunteer"
      subtitle={[event.title, datesOf(event)].filter(Boolean).join(', ')}
      submitLabel="Propose volunteer"
      form={form}
      onSubmit={submit}
      onClose={onClose}
    >
      <MemberSearch choices={choices} />
      <MemberSelect label="Volunteer" choices={choices} value={draft.member_id} onChange={(member_id) => set({ member_id })} />
      <CodeSelect label="Role" value={draft.role} options={VOLUNTEER_ROLES} onChange={(role) => set({ role })} />
      {days.length > 0 && (
        <Field label="Needed for">
          <Select value={place} onChange={choosePlace}>
            <option value="">The whole retreat</option>
            {days.map((one) => (
              <option key={one.id} value={one.id}>
                Day {one.day_number}
              </option>
            ))}
            {sessions
              .filter((one) => one.state === 'PLANNED')
              .map((one) => (
                <option key={one.id} value={one.id}>
                  Day {one.day.day_number}: {one.title}
                </option>
              ))}
          </Select>
        </Field>
      )}
      {session ? (
        <p className="text-sm text-ink-soft">
          {timesOf(session) ? `The session sets the times: ${timesOf(session)}. If it moves, the booking moves with it.` : 'Give this session its times before booking anybody for it.'}
        </p>
      ) : (
        <div className="grid gap-4 sm:grid-cols-2">
          <DateInput label="From" value={period.fromDate} onChange={(fromDate) => setTimes({ fromDate })} />
          <TimeInput label="Starting at" value={period.fromTime} onChange={(fromTime) => setTimes({ fromTime })} />
          <DateInput label="Until" value={period.untilDate} onChange={(untilDate) => setTimes({ untilDate })} />
          <TimeInput label="Ending at" value={period.untilTime} onChange={(untilTime) => setTimes({ untilTime })} />
        </div>
      )}
      <Switch label="Nobody else can book them in this time" checked={draft.exclusive} onChange={(e) => set({ exclusive: e.target.checked })} />
      {draft.exclusive && (
        <div className="grid gap-4 sm:grid-cols-2">
          <CountField label="Minutes kept free before" value={draft.before} onChange={(before) => set({ before })} />
          <CountField label="Minutes kept free after" value={draft.after} onChange={(after) => set({ after })} />
        </div>
      )}
    </FormDrawer>
  )
}
