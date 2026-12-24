import { useQueryClient } from '@tanstack/react-query'
import { scholarshipKeys } from '../api/keys'
import { staffApi } from '../api/staffApi'
import type {
  ApplicationChange,
  ApplicationDetail,
  ApplicationTransition,
  AssignmentChange,
  AwardDetail,
  AwardTerms,
  DecisionCreate,
  Reconsideration,
  ReviewCreate,
} from '../api/types'
import type { AwardCommand } from '../model/enums'
import { refreshAround } from './refresh'
import { useWrite, type Write } from './useWrite'

type Known = Partial<Pick<ApplicationDetail, 'state' | 'version' | 'current_revision' | 'current_material_revision'>>
type Step<T> = Pick<Write<T>, 'send' | 'fallback' | 'stepUp'> & { name: string; content: unknown; known?: (saved: T) => Known }
type Saved = () => void

/**
 * Every staff change to one case. `purpose` completes "Confirm it is you to …" in the step-up check.
 * Each change is made against the versions on screen, so nobody acts on a case they have not seen.
 */
export function useApplicationMutations(detail: ApplicationDetail, purpose: string) {
  const client = useQueryClient()
  const { save, ...form } = useWrite(purpose)
  const { id, version } = detail

  const reload = () => {
    refreshAround(client)
    return client.invalidateQueries({ queryKey: scholarshipKeys.case(id) })
  }

  const change = <T>({ name, content, known, ...step }: Step<T>, onSaved: Saved) =>
    save<T>(
      {
        ...step,
        intent: [name, id, version, content],
        onStale: () => void reload(),
        settle: async (saved) => {
          const patch = known?.(saved)
          if (patch) {
            // A read that started before the save would otherwise land after it and put the old case back.
            await client.cancelQueries({ queryKey: scholarshipKeys.case(id) })
            client.setQueryData<ApplicationDetail>(scholarshipKeys.detail(id), (current) => current && { ...current, ...patch })
          }
          await reload()
        },
      },
      onSaved,
    )

  /** Once a person steps away, the case is closed to them, so what they had loaded is dropped. */
  const leave = <T>({ name, content, ...step }: Step<T>, onSaved: Saved) =>
    save<T>(
      {
        ...step,
        intent: [name, id, version, content],
        onStale: () => void reload(),
        settle: async () => {
          await client.cancelQueries({ queryKey: scholarshipKeys.case(id) })
          client.removeQueries({ queryKey: scholarshipKeys.case(id) })
          refreshAround(client)
        },
      },
      onSaved,
    )

  return {
    ...form,
    revise: (input: ApplicationChange, onSaved: Saved) =>
      change(
        {
          name: 'revise',
          content: input,
          send: (key) => staffApi.reviseApplication(id, input, { key, version }),
          known: ({ state, version, current_revision, current_material_revision }) => ({ state, version, current_revision, current_material_revision }),
          fallback: 'The change could not be saved. Try again.',
        },
        onSaved,
      ),
    move: (step: ApplicationTransition, onSaved: Saved) =>
      change(
        {
          name: 'move',
          content: step,
          send: (key) => staffApi.moveApplication(id, step, { key, version }),
          known: ({ state, version, current_revision, current_material_revision }) => ({ state, version, current_revision, current_material_revision }),
          fallback: 'The application could not be changed. Try again.',
        },
        onSaved,
      ),
    changeReviewer: (input: AssignmentChange, onSaved: Saved) =>
      change(
        {
          name: 'reviewer',
          content: input,
          send: (key) => staffApi.changeAssignment(id, input, { key, version }),
          known: (saved) => ({ state: saved.application_state, version: saved.application_version }),
          fallback: 'The reviewers could not be changed. Try again.',
        },
        onSaved,
      ),
    declareConflictFor: (assignment: { id: string; version: number }, reason: string, onSaved: Saved) => {
      const input = { reason, expected_application_version: version }
      change(
        {
          name: 'conflict',
          content: [assignment, input],
          send: (key) => staffApi.declareConflict(id, assignment.id, input, { key, version: assignment.version }),
          known: (saved) => ({ state: saved.application_state, version: saved.application_version }),
          fallback: 'The conflict could not be recorded. Try again.',
        },
        onSaved,
      )
    },
    stepAway: (reason: string, onSaved: Saved) =>
      leave(
        {
          name: 'step-away',
          content: reason,
          send: (key) => staffApi.stepAway(id, reason, { key, version }),
          fallback: 'Your conflict could not be recorded. Try again.',
        },
        onSaved,
      ),
    recommend: (assignment: { id: string; version: number }, input: Pick<ReviewCreate, 'recommendation' | 'rationale'>, onSaved: Saved) => {
      const review: ReviewCreate = { ...input, case_revision: detail.current_revision, expected_application_version: version }
      change(
        {
          name: 'review',
          content: [assignment, review],
          send: (key) => staffApi.submitReview(assignment.id, review, { key, version: assignment.version }),
          known: (saved) => ({ state: saved.application_state, version: saved.application_version }),
          fallback: 'Your recommendation could not be saved. Try again.',
        },
        onSaved,
      )
    },
    decide: (input: Omit<DecisionCreate, 'case_revision'>, onSaved: Saved) => {
      const decision: DecisionCreate = { ...input, case_revision: detail.current_revision }
      change(
        {
          name: 'decide',
          content: decision,
          send: (key) => staffApi.recordDecision(id, decision, { key, version }),
          known: (saved) => ({ state: saved.application_state, version: saved.version }),
          fallback: 'The decision could not be recorded. Try again.',
          stepUp: true,
        },
        onSaved,
      )
    },
    reconsider: (input: Reconsideration, onSaved: Saved) =>
      change(
        {
          name: 'reconsider',
          content: input,
          send: (key) => staffApi.reconsider(id, input, { key, version }),
          known: ({ state, version, current_revision, current_material_revision }) => ({ state, version, current_revision, current_material_revision }),
          fallback: 'The decision could not be reopened. Try again.',
          stepUp: true,
        },
        onSaved,
      ),
    createAward: (terms: AwardTerms, reason: string, onSaved: Saved) =>
      change(
        {
          name: 'award-create',
          content: [terms, reason],
          send: (key) => staffApi.createAward(id, terms, reason, { key, version }),
          fallback: 'The award could not be created. Try again.',
          stepUp: true,
        },
        onSaved,
      ),
    updateAward: (award: AwardDetail, changes: Partial<AwardTerms>, onSaved: Saved) =>
      change(
        {
          name: 'award-update',
          content: [award.id, award.version, changes],
          send: (key) => staffApi.updateAward(award.id, changes, { key, version: award.version }),
          fallback: 'The award could not be saved. Try again.',
        },
        onSaved,
      ),
    moveAward: (award: AwardDetail, action: AwardCommand, reason: string, onSaved: Saved) =>
      change(
        {
          name: 'award-move',
          content: [award.id, award.version, action, reason],
          send: (key) => staffApi.moveAward(award.id, action, reason, { key, version: award.version }),
          fallback: 'The award could not be changed. Try again.',
          stepUp: true,
        },
        onSaved,
      ),
  }
}
