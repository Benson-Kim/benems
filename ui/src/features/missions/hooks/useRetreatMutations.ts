import { missionsApi } from '../api/missionsApi'
import type {
  AttendanceEntry,
  CursorPage,
  DayAttendance,
  RetreatDay,
  RetreatDayChanges,
  RetreatSession,
  SchoolCount,
  SchoolCountChanges,
  SchoolCountInput,
  SessionChanges,
  SessionInput,
} from '../api/types'
import { COUNT_WORDS, DAY_WORDS, SESSION_WORDS } from '../model/errors'
import { useMissionsWrite, type Ref, type Saved } from './useMissionsWrite'

/** Changes to one retreat day and what happens on it. Each form uses its own. */
export function useRetreatMutations() {
  const { keys, form, add, change } = useMissionsWrite('change this retreat day')
  return {
    form,
    updateDay: (ref: Ref, changes: Partial<RetreatDayChanges>, onSaved?: Saved<RetreatDay>) =>
      change(
        ref,
        { intent: ['day', changes], fallback: 'The day could not be saved. Try again.', words: DAY_WORDS, shownAt: (saved: RetreatDay) => keys.day(saved.id), onSaved },
        (options) => missionsApi.updateDay(ref.id, changes, options),
      ),
    addSession: (dayId: string, input: SessionInput, onSaved?: Saved<RetreatSession>) =>
      add({ intent: [dayId, 'session', input], fallback: 'The session could not be added. Try again.', words: DAY_WORDS, onSaved }, (options) =>
        missionsApi.createSession(dayId, input, options),
      ),
    updateSession: (ref: Ref, changes: Partial<SessionChanges>, onSaved?: Saved<RetreatSession>) =>
      change(
        ref,
        {
          intent: ['session', changes],
          fallback: 'The session could not be saved. Try again.',
          words: SESSION_WORDS,
          shownAt: (saved: RetreatSession) => keys.session(saved.id),
          onSaved,
        },
        (options) => missionsApi.updateSession(ref.id, changes, options),
      ),
    recordAttendance: (dayId: string, entries: AttendanceEntry[], onSaved?: Saved<CursorPage<DayAttendance>>) =>
      add({ intent: [dayId, 'attendance', entries], fallback: 'Attendance could not be saved. Try again.', words: DAY_WORDS, onSaved }, (options) =>
        missionsApi.recordAttendance(dayId, entries, options),
      ),
    addCount: (dayId: string, input: SchoolCountInput, onSaved?: Saved<SchoolCount>) =>
      add({ intent: [dayId, 'count', input], fallback: 'The school could not be added. Try again.', words: DAY_WORDS, onSaved }, (options) =>
        missionsApi.addCount(dayId, input, options),
      ),
    updateCount: (row: Ref & Pick<SchoolCount, 'day_id'>, changes: Partial<SchoolCountChanges>, onSaved?: Saved<SchoolCount>) =>
      change(row, { intent: ['count', changes], fallback: 'The count could not be saved. Try again.', words: COUNT_WORDS, onSaved }, (options) =>
        missionsApi.updateCount(row, changes, options),
      ),
  }
}
