import { can } from '@/lib/permissions'
import { useSignedInUser } from '@/lib/session'
import { isRetreatKind } from '@/lib/scopeKinds'
import { canDeleteRosterMember, canManageRoster, rosterContext } from '@/lib/teamAccess'

/** What the pages offer this person. The server decides again on every change. */
export function useTeamAccess() {
  const user = useSignedInUser()
  const managesOrganization = canManageRoster(user)
  const managesSomewhere = can(user, 'team.manage', { grantExpiresAt: user.grantExpiresAt })
  const holds = (...kinds: string[]) => managesSomewhere && user.scope.some((scope) => kinds.includes(scope.kind))
  // Access to one day or session counts as its event in `scope`, but opens only that part of it.
  const inUse = user.choices.find((choice) => choice.id === user.activeGrantId)?.scopeType
  const isPartOfEvent = inUse !== undefined && isRetreatKind(inUse)
  return {
    /** Members belong to the whole organization, so one event's coordinator cannot change them. */
    canManageMembers: managesOrganization,
    canDeleteMembers: canDeleteRosterMember(user),
    canLinkAccounts: can(user, 'access.grant', rosterContext(user)),
    managesOrganization,
    /** A task belongs to an event or a session, never to a day. */
    canAddTasks: managesOrganization || (holds('EVENT') && inUse !== 'RETREAT_DAY'),
    /** Their tasks have to name a session, because the rest of the event is not theirs. */
    needsSession: !managesOrganization && inUse === 'RETREAT_SESSION',
    canAddDuties: managesOrganization || (holds('EVENT', 'SCHOOL') && !isPartOfEvent),
  }
}
