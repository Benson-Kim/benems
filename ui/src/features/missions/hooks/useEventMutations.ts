import { missionsApi } from '../api/missionsApi'
import type { EventChanges, EventInput, ProgrammeEvent } from '../api/types'
import type { PhaseCommand } from '../model/enums'
import { EVENT_WORDS } from '../model/errors'
import { useMissionsWrite, type Ref, type Saved } from './useMissionsWrite'

/** Changes to one event of any type. Each form or dialog uses its own. */
export function useEventMutations() {
  const { keys, form, add, change } = useMissionsWrite('change this event')
  const step = (intent: readonly unknown[], fallback: string, onSaved?: Saved<ProgrammeEvent>) => ({
    intent,
    fallback,
    onSaved,
    words: EVENT_WORDS,
    shownAt: (saved: ProgrammeEvent) => keys.event(saved.id),
  })
  return {
    form,
    create: (input: EventInput, onSaved?: Saved<ProgrammeEvent>) =>
      add(step(['create', input], 'The event could not be added. Try again.', onSaved), (options) => missionsApi.createEvent(input, options)),
    update: (ref: Ref, changes: Partial<EventChanges>, onSaved?: Saved<ProgrammeEvent>) =>
      change(ref, step(['update', changes], 'The event could not be saved. Try again.', onSaved), (options) => missionsApi.updateEvent(ref.id, changes, options)),
    move: (ref: Ref, command: PhaseCommand, onSaved?: Saved<ProgrammeEvent>) =>
      change(ref, step(['move', command], 'The phase could not be changed. Try again.', onSaved), (options) => missionsApi.moveEvent(ref.id, command, options)),
    archive: (ref: Ref, reason: string, onSaved?: Saved<ProgrammeEvent>) =>
      change(ref, step(['archive', reason], 'This could not be archived. Try again.', onSaved), (options) => missionsApi.archiveEvent(ref.id, reason, options)),
    restore: (ref: Ref, onSaved?: Saved<ProgrammeEvent>) =>
      change(ref, step(['restore'], 'This could not be restored. Try again.', onSaved), (options) => missionsApi.restoreEvent(ref.id, options)),
  }
}
