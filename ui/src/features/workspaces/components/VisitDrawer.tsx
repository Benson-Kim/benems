import type { ReactNode } from 'react'
import { FormDrawer } from '@/components/records/FormDrawer'
import { Field, TextField } from '@/components/records/parts'
import { useDraft } from '@/components/records/useDraft'
import { DateField } from '@/components/ui/DateField'
import { TextArea } from '@/components/ui/TextArea'
import { TimeField } from '@/components/ui/TimeField'
import { formatDate, orgTodayIso } from '@/lib/dates'
import { isNoLongerOpen } from '@/lib/records/failures'
import type { BusySlot, SchoolWindow } from '../api/types'
import { useCalendar, useWindow } from '../hooks/queries'
import { useWindowMutations } from '../hooks/useWorkspaceMutations'
import { clashesWith, clockOf, periodOf, slotOf, timesOf, visitChanges, visitDraftOf, visitWords } from '../model/calendar'
import { MAX_NOTE, MAX_TITLE, windowProblem } from '../model/validation'

interface VisitDrawerProps {
  schoolId: string
  workspaceId: string
  /** The visit to change; left out for a new one. */
  visit?: SchoolWindow
  onClose: () => void
  onSaved: (saved: SchoolWindow) => void
}

/** Plans a visit, or changes one. When somebody else changed it meanwhile, what was typed is kept until the person has seen that. */
export function VisitDrawer({ schoolId, workspaceId, visit, onClose, onSaved }: Readonly<VisitDrawerProps>) {
  const { form, plan, changeVisit } = useWindowMutations()
  const found = useWindow(visit?.id ?? '')
  const latest = found.data && visit && found.data.version > visit.version ? found.data : (visit ?? null)
  const edit = useDraft(latest, visitDraftOf, visitWords)
  const { draft, set } = edit
  const changes = visitChanges(edit.base, draft)
  const slot = latest && !('starts_at' in changes) ? { starts_at: latest.starts_at, ends_at: latest.ends_at } : slotOf(draft)
  const isTimed = Boolean(slot.starts_at && slot.ends_at)
  const calendar = useCalendar(draft.day ? schoolId : '', periodOf((draft.day || orgTodayIso()).slice(0, 7)))
  const lastDay = slot.ends_at && clockOf(slot.ends_at).day
  const submit = () => {
    const input = { workspace_id: workspaceId, title: draft.title.trim(), note: draft.note.trim(), ...slot }
    const problem = windowProblem(input)
    if (problem) return form.refuse(problem)
    if (!latest) return plan(schoolId, input, onSaved)
    if (Object.keys(changes).length === 0) return onClose()
    changeVisit({ id: latest.id, version: edit.version }, changes, onSaved)
  }
  return (
    <FormDrawer
      title={visit ? 'Change the visit' : 'Plan a visit'}
      subtitle="Other committees see that the school is busy, and nothing about who is coming or why."
      submitLabel={visit ? 'Save' : 'Plan visit'}
      form={form}
      edit={edit}
      closed={whyClosed(latest, found.error)}
      onSubmit={submit}
      onClose={onClose}
    >
      <TextField label="What it is for" value={draft.title} maxLength={MAX_TITLE} onChange={(title) => set({ title })} />
      <Field label="Day">
        <DateField value={draft.day} onChange={(day) => set({ day })} />
      </Field>
      <div className="grid grid-cols-2 gap-3">
        <Field label="From">
          <TimeField value={draft.from} onChange={(from) => set({ from })} />
        </Field>
        <Field label="To">
          <TimeField value={draft.to} onChange={(to) => set({ to })} />
        </Field>
      </div>
      {draft.day && lastDay > draft.day && <Caution>This visit ends on {formatDate(lastDay)}. Another day or time here makes it end on the day it starts.</Caution>}
      {draft.day && draft.day < orgTodayIso() && <Caution>This day has passed. Go on only to record a visit that took place.</Caution>}
      {isTimed && <BusyThen calendar={calendar} slot={slot} movedId={visit?.id} />}
      <Field label="Note (optional)">
        <TextArea rows={3} maxLength={MAX_NOTE} value={draft.note} onChange={(e) => set({ note: e.target.value })} />
      </Field>
    </FormDrawer>
  )
}

const Caution = ({ children }: Readonly<{ children: ReactNode }>) => (
  <p role="status" className="rounded-lg bg-warning/10 px-3 py-2 text-sm text-ink">
    {children}
  </p>
)

const whyClosed = (visit: SchoolWindow | null, error: Error | null) => {
  if (visit?.state === 'cancelled') return 'Somebody cancelled this visit, so it cannot be changed. Plan a new one instead.'
  return isNoLongerOpen(error) ? 'This visit is no longer open to you. It may have been removed, or your access may have changed.' : null
}

interface BusyThenProps {
  calendar: ReturnType<typeof useCalendar>
  slot: BusySlot
  movedId?: string
}

/** Whether the school is free at that time, also when that is not known. */
function BusyThen({ calendar: { data, isError }, slot, movedId }: Readonly<BusyThenProps>) {
  if (!data) return <Caution>{isError ? 'It could not be checked whether the school is busy then. You can still go on.' : 'Checking whether the school is busy then…'}</Caution>
  const clashes = clashesWith(slot, data, movedId)
  if (clashes.length === 0) return null
  return <Caution>The school is already busy then: {clashes.map(({ visit, ...at }) => (visit ? `${visit.title}, ` : '') + timesOf(at)).join('; ')}. You can still go on.</Caution>
}
