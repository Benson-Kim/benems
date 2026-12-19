import { UserFacingError } from './errors'
import type { signedInUser } from './session'

export type Actor = Pick<typeof signedInUser, 'role'>

export type Action = 'mission.editPlannedCount' | 'allocation.approve' | 'allocation.withdrawApproval'

const rules: Record<Action, { roles: readonly string[]; refusal: string }> = {
  'mission.editPlannedCount': {
    roles: ['System Admin', 'Mission coordinator', 'Retreat coordinator'],
    refusal: 'Only a mission or retreat coordinator can change a planned count.',
  },
  'allocation.approve': {
    roles: ['System Admin', 'Mission coordinator'],
    refusal: 'Only a mission coordinator can approve an allocation.',
  },
  'allocation.withdrawApproval': {
    roles: ['System Admin', 'Mission coordinator'],
    refusal: 'Only a mission coordinator can withdraw an approval.',
  },
}

export const can = (actor: Actor, action: Action) => rules[action].roles.includes(actor.role)

export const refusal = (actor: Actor, action: Action) => (can(actor, action) ? null : rules[action].refusal)

export function assertAllowed(actor: Actor, action: Action) {
  const problem = refusal(actor, action)
  if (problem) throw new UserFacingError(problem)
}
