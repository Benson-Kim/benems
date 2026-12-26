import { missionsApi } from '../api/missionsApi'
import type { Mission, MissionChanges, MissionInput, PlanDecision, ProgrammeEvent, RescheduleInput, RetreatInput, SchoolVisit, VisitChanges, VisitInput } from '../api/types'
import type { ApprovalCategory, ApprovalOutcome } from '../model/enums'
import { TRIP_WORDS, VISIT_WORDS } from '../model/errors'
import { useMissionsWrite, type Ref, type Saved } from './useMissionsWrite'

/** Changes to one mission trip and its plan. Each form or dialog uses its own. */
export function useMissionMutations() {
  const { keys, form, add, change } = useMissionsWrite('change this mission trip')
  const step = <T>(intent: readonly unknown[], fallback: string, onSaved?: Saved<T>) => ({ intent, fallback, onSaved, words: TRIP_WORDS })
  const shownAt = (saved: Mission) => keys.mission(saved.id)
  return {
    form,
    create: (input: MissionInput, onSaved?: Saved<Mission>) =>
      add({ ...step(['create', input], 'The mission trip could not be added. Try again.', onSaved), shownAt }, (options) => missionsApi.createMission(input, options)),
    update: (ref: Ref, changes: Partial<MissionChanges>, onSaved?: Saved<Mission>) =>
      change(ref, { ...step(['update', changes], 'The mission trip could not be saved. Try again.', onSaved), shownAt }, (options) =>
        missionsApi.updateMission(ref.id, changes, options),
      ),
    reschedule: (ref: Ref, input: RescheduleInput, onSaved?: Saved<Mission>) =>
      change(ref, { ...step(['reschedule', input], 'The programme could not be moved. Try again.', onSaved), shownAt }, (options) =>
        missionsApi.reschedule(ref.id, input, options),
      ),
    /** The version sent is the plan the person read, so nobody decides on a plan that has just changed. */
    decide: (ref: Ref, category: ApprovalCategory, outcome: ApprovalOutcome, onSaved?: Saved<PlanDecision>) =>
      change(ref, { ...step(['decide', category, outcome], 'The decision could not be recorded. Try again.', onSaved), stepUp: true }, (options) =>
        missionsApi.decidePlan(ref.id, { category, outcome }, options),
      ),
    createRetreat: (ref: Ref, input: RetreatInput, onSaved?: Saved<ProgrammeEvent>) =>
      change(ref, step(['retreat', input], 'The retreat could not be added. Try again.', onSaved), (options) => missionsApi.createRetreat(ref.id, input, options)),
    createVisit: (ref: Ref, input: VisitInput, onSaved?: Saved<SchoolVisit>) =>
      change(ref, step(['visit', input], 'The school visit could not be added. Try again.', onSaved), (options) => missionsApi.createVisit(ref.id, input, options)),
    updateVisit: (ref: Ref, changes: Partial<VisitChanges>, onSaved?: Saved<SchoolVisit>) =>
      change(
        ref,
        {
          ...step(['update-visit', changes], 'The school visit could not be saved. Try again.', onSaved),
          words: VISIT_WORDS,
          shownAt: (saved: SchoolVisit) => keys.visit(saved.id),
        },
        (options) => missionsApi.updateVisit(ref.id, changes, options),
      ),
  }
}
