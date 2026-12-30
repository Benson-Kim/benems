import { useState } from 'react'
import { Select } from '@/components/ui/Select'
import type { RetreatDay } from '../api/types'
import { useAttendance } from '../hooks/queries'
import { useRetreatMutations } from '../hooks/useRetreatMutations'
import { attendanceProblem, entriesOf, isOutdated, mark, type AttendanceDraft } from '../model/attendance'
import { ATTENDANCES, label, type Attendance } from '../model/enums'
import { DAY_WORDS, loadFailure } from '../model/errors'
import { FormDrawer } from './FormDrawer'
import { LoadFailure, LoadMore } from './parts'

interface Props {
  day: RetreatDay
  onClose: () => void
  onSaved: (count: number) => void
}

export function DayAttendanceDrawer({ day, onClose, onSaved }: Readonly<Props>) {
  const { form, recordAttendance } = useRetreatMutations()
  const { list, rows } = useAttendance(day.id)
  const [draft, setDraft] = useState<AttendanceDraft>({})
  const entries = entriesOf(draft, rows)
  // People already read can still be recorded when the next page fails
  const isBroken = list.isError && !list.isFetchNextPageError

  const submit = () => {
    const problem = attendanceProblem(draft, rows)
    if (problem) return form.refuse(problem)
    recordAttendance(day.id, entries, () => onSaved(entries.length))
  }

  return (
    <FormDrawer
      title={`Attendance on day ${day.day_number}`}
      subtitle="Adults taking part in the retreat. Students are counted for each school instead."
      width="max-w-lg"
      submitLabel={entries.length ? `Save ${entries.length}` : 'Save'}
      form={form}
      isReady={!list.isPending && !isBroken}
      onSubmit={submit}
      onClose={onClose}
    >
      {list.isPending && <p className="text-sm text-ink-soft">Loading…</p>}
      {isBroken && <LoadFailure message={loadFailure(list.error, 'The attendance list', DAY_WORDS)} retry={list.refetch} busy={list.isFetching} />}
      {list.isSuccess && rows.length === 0 && <p className="text-sm text-ink-soft">Nobody has been added to the retreat yet.</p>}
      <ul className="space-y-3">
        {rows.map((row) => (
          <li key={row.participation_id} className="grid items-center gap-2 sm:grid-cols-[1fr_10rem]">
            <span className="text-sm text-ink">
              <span className="font-medium">{row.member_name}</span>
              <span className="block text-xs text-ink-soft">{label(row.group)}</span>
              {isOutdated(draft, row) && <span className="block text-xs text-warning">Somebody else recorded “{label(row.attendance)}” meanwhile. Choose again.</span>}
            </span>
            <Select
              aria-label={`Attendance of ${row.member_name}`}
              value={draft[row.participation_id]?.attendance ?? row.attendance}
              onChange={(value) => setDraft((current) => mark(current, row, value as Attendance))}
            >
              {ATTENDANCES.map((attendance) => (
                <option key={attendance} value={attendance}>
                  {label(attendance)}
                </option>
              ))}
            </Select>
          </li>
        ))}
      </ul>
      <LoadMore list={list} what="people" />
    </FormDrawer>
  )
}
