import { currentBeneficiaries } from './beneficiaryList'
import { counted } from './counted'
import { UserFacingError } from './errors'
import { eventStore, isMission } from './eventStore'
import { memberCommitments } from './team'
import { teamMemberStore, type StoredTeamMember } from './teamMembers'

export type TeamMemberInput = Pick<StoredTeamMember, 'name' | 'roles' | 'county' | 'since' | 'onLeave' | 'activeUntil'>

export type MemberRef = Pick<StoredTeamMember, 'id' | 'name' | 'version'>

export class MemberInUseError extends UserFacingError {}

const caseloadOf = (name: string) => currentBeneficiaries().filter((b) => b.caseOwner === name).length

export function memberHolds(member: MemberRef, today?: string): string[] {
  const { duties, openTasks } = memberCommitments(member.id, today)
  const events = eventStore
    .list()
    .filter((e) => !e.archivedAt && (isMission(e) ? e.usLiaisonId : e.ownerId) === member.id).length
  return [
    ...counted(caseloadOf(member.name), 'beneficiary', 'beneficiaries'),
    ...counted(duties, 'current duty', 'current duties'),
    ...counted(openTasks, 'open task', 'open tasks'),
    ...counted(events, 'event', 'events'),
  ]
}


/** A member needs a first and last name; null when the name is fine. */
export const fullNameProblem = (name: string) => (name.trim().split(/\s+/).length < 2 ? 'Enter the member’s first and last name.' : null)

export async function createTeamMember(input: TeamMemberInput) {
  return teamMemberStore.create({ ...input, graduateId: null, userId: null })
}

export async function updateTeamMember(member: StoredTeamMember, input: TeamMemberInput) {
  const caseload = caseloadOf(member.name)
  if (input.name !== member.name && caseload > 0)
    throw new MemberInUseError(
      `${member.name} is case owner for ${counted(caseload, 'beneficiary', 'beneficiaries')[0]}. Reassign them before changing the name.`,
    )
  return teamMemberStore.update(member.id, member.version, input)
}

export async function archiveTeamMember(member: MemberRef, reason: string) {
  return teamMemberStore.archive(member.id, member.version, reason)
}

export async function restoreTeamMember(member: MemberRef) {
  return teamMemberStore.restore(member.id, member.version)
}

export async function deleteTeamMember(member: MemberRef) {
  const holds = memberHolds(member)
  if (holds.length > 0)
    throw new MemberInUseError(`${member.name} still holds ${holds.join(', ')}. Reassign them before deleting.`)
  teamMemberStore.remove(member.id, member.version)
}
