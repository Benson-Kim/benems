import { missionsApi } from '../api/missionsApi'
import type {
  AssignmentInput,
  LogisticsChanges,
  LogisticsInput,
  LogisticsItem,
  ParticipantChanges,
  ParticipantInput,
  Participation,
  VolunteerAssignment,
} from '../api/types'
import { EVENT_WORDS, ITEM_WORDS, PARTICIPANT_WORDS, VOLUNTEER_WORDS } from '../model/errors'
import { useMissionsWrite, type Ref, type Saved } from './useMissionsWrite'

type Row = Ref & { event_id: string }

export function useParticipantMutations() {
  const { form, add, change } = useMissionsWrite('change who takes part')
  return {
    form,
    addPerson: (eventId: string, input: ParticipantInput, onSaved?: Saved<Participation>) =>
      add({ intent: [eventId, 'add', input], fallback: 'The person could not be added. Try again.', words: EVENT_WORDS, onSaved }, (options) =>
        missionsApi.addParticipant(eventId, input, options),
      ),
    update: (row: Row, changes: Partial<ParticipantChanges>, onSaved?: Saved<Participation>) =>
      change(row, { intent: ['update', changes], fallback: 'The change could not be saved. Try again.', words: PARTICIPANT_WORDS, onSaved }, (options) =>
        missionsApi.updateParticipant(row, changes, options),
      ),
  }
}

export function useVolunteerMutations() {
  const { form, add, change } = useMissionsWrite('change this volunteer booking')
  return {
    form,
    propose: (eventId: string, input: AssignmentInput, onSaved?: Saved<VolunteerAssignment>) =>
      add({ intent: [eventId, 'propose', input], fallback: 'The volunteer could not be proposed. Try again.', words: EVENT_WORDS, onSaved }, (options) =>
        missionsApi.proposeVolunteer(eventId, input, options),
      ),
    confirm: (ref: Ref, onSaved?: Saved<VolunteerAssignment>) =>
      change(ref, { intent: ['confirm'], fallback: 'The volunteer could not be confirmed. Try again.', words: VOLUNTEER_WORDS, onSaved }, (options) =>
        missionsApi.confirmVolunteer(ref.id, options),
      ),
    release: (ref: Ref, onSaved?: Saved<VolunteerAssignment>) =>
      change(ref, { intent: ['release'], fallback: 'The volunteer could not be released. Try again.', words: VOLUNTEER_WORDS, onSaved }, (options) =>
        missionsApi.releaseVolunteer(ref.id, options),
      ),
  }
}

export function useLogisticsMutations() {
  const { form, add, change } = useMissionsWrite('change the logistics')
  return {
    form,
    addItem: (eventId: string, input: LogisticsInput, onSaved?: Saved<LogisticsItem>) =>
      add({ intent: [eventId, 'add', input], fallback: 'The item could not be added. Try again.', words: EVENT_WORDS, onSaved }, (options) =>
        missionsApi.addLogistics(eventId, input, options),
      ),
    update: (row: Row, changes: Partial<LogisticsChanges>, onSaved?: Saved<LogisticsItem>) =>
      change(row, { intent: ['update', changes], fallback: 'The item could not be saved. Try again.', words: ITEM_WORDS, onSaved }, (options) =>
        missionsApi.updateLogistics(row, changes, options),
      ),
  }
}
