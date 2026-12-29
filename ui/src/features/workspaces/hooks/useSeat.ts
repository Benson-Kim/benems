import { can } from '@/lib/permissions'
import { useSignedInUser } from '@/lib/session'
import type { OwnWorkspace } from '../api/types'

/** What someone can do on a committee, from their role and their seat. The server decides again on every request. */
export function useSeat(workspace: OwnWorkspace | null) {
  const user = useSignedInUser()
  const office = workspace?.office ?? null
  const isOpen = !workspace?.archived_at
  const isMember = workspace !== null && !workspace.is_guest && can(user, 'collaboration.view')
  const takesPart = isOpen && office !== null && can(user, 'workspace.takePart')
  const canRemove = can(user, 'workspace.create') || (office === 'chair' && can(user, 'workspace.appoint'))
  return {
    accountId: user.accountId,
    canRemove,
    // A seat on a safeguarding committee comes with clearance, which a chair cannot give
    canAppoint: canRemove && isOpen && (!workspace?.is_safeguarding_compartment || can(user, 'workspace.create')),
    canArchive: can(user, 'workspace.create'),
    takesPart,
    votes: takesPart && workspace?.voting_member === true,
    leads: takesPart && (office === 'chair' || office === 'secretary'),
    seesMotions: isMember,
    seesBudgets: isMember && can(user, 'finance.budget.view'),
    seesSharing: isMember && !workspace.is_safeguarding_compartment,
    seesCalendar: !workspace?.is_safeguarding_compartment && can(user, 'coordination.view'),
  }
}
