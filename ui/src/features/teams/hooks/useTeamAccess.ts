import { can } from '@/lib/permissions'
import { useSignedInUser } from '@/lib/session'
import { canDeleteRosterMember, canManageRoster, rosterContext } from '@/lib/teamAccess'

/** What the pages offer this person. The server decides again on every change. */
export function useTeamAccess() {
  const user = useSignedInUser()
  const managesOrganization = canManageRoster(user)
  const managesSomewhere = can(user, 'team.manage', { grantExpiresAt: user.grantExpiresAt })
  const holds = (...kinds: string[]) => managesSomewhere && user.scope.some((scope) => kinds.includes(scope.kind))
  return {
    /** Members belong to the whole organization, so one event's coordinator cannot change them. */
    canManageMembers: managesOrganization,
    canDeleteMembers: canDeleteRosterMember(user),
    canLinkAccounts: can(user, 'access.grant', rosterContext(user)),
    managesOrganization,
    canAddTasks: managesOrganization || holds('EVENT'),
    canAddDuties: managesOrganization || holds('EVENT', 'SCHOOL'),
  }
}
