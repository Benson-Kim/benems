import { beneficiaryStore, currentBeneficiaries } from './beneficiaryList'
import { counted } from './counted'
import { partsOfIso } from './dates'
import { UserFacingError } from './errors'
import { ConflictError } from './mockStore'
import { rosterContext } from './teamAccess'
import { assertAllowed } from './permissions'
import { signedInUser } from './session'
import { eventStore, isMission } from './eventStore'
import { taskStore } from './taskStore'
import { memberCommitments } from './team'
import { currentMembers, teamMemberStore, volunteerRoles, type StoredTeamMember } from './teamMembers'

export type TeamMemberInput = Pick<StoredTeamMember, 'name' | 'roles' | 'county' | 'since' | 'onLeave' | 'activeUntil'>

export type MemberRef = Pick<StoredTeamMember, 'id' | 'name' | 'version'>

export class MemberInUseError extends UserFacingError {}

const caseloadOf = (name: string) => currentBeneficiaries().filter((b) => b.caseOwner === name).length

export function memberHolds(member: MemberRef, today?: string): string[] {
  const { duties, openTasks } = memberCommitments(member.id, today)
  const graduateFollowUps = currentBeneficiaries().filter((b) => b.graduate?.followUp?.ownerId === member.id).length
  const collabTasks = taskStore
    .list()
    .filter(
      (t) =>
        !t.archivedAt &&
        t.state !== 'DONE' &&
        t.state !== 'CANCELLED' &&
        t.ownerId !== member.id &&
        t.collaboratorIds.includes(member.id),
    ).length
  const events = eventStore
    .list()
    .filter(
      (e) =>
        !e.archivedAt &&
        (isMission(e)
          ? e.usLiaisonId === member.id ||
            e.kenyaCoordinatorId === member.id ||
            e.retreat.some((d) => d.sessions.some((s) => s.ownerId === member.id) || d.schoolCounts.some((c) => c.custodianId === member.id)) ||
            e.logistics.some((l) => l.responsibleId === member.id)
          : e.ownerId === member.id),
    ).length
  return [
    ...counted(caseloadOf(member.name), 'beneficiary', 'beneficiaries'),
    ...counted(graduateFollowUps, 'graduate follow-up', 'graduate follow-ups'),
    ...counted(duties, 'current duty', 'current duties'),
    ...counted(openTasks, 'open task', 'open tasks'),
    ...counted(collabTasks, 'open task as collaborator', 'open tasks as collaborator'),
    ...counted(events, 'event', 'events'),
  ]
}


/** A member needs a first and last name; null when the name is fine. */
export const fullNameProblem = (name: string) => (name.trim().split(/\s+/).length < 2 ? 'Enter the member’s first and last name.' : null)

function assertMemberDates(input: Pick<TeamMemberInput, 'since' | 'activeUntil'>) {
  if (input.since && !partsOfIso(input.since)) throw new UserFacingError('Enter a valid start date (YYYY-MM-DD).')
  if (input.activeUntil && !partsOfIso(input.activeUntil)) throw new UserFacingError('Enter a valid end date (YYYY-MM-DD).')
  if (input.since && input.activeUntil && input.activeUntil < input.since) {
    throw new UserFacingError('Active until cannot be before the date they joined.')
  }
}

const cleanName = (name: string) => name.trim().replace(/\s+/g, ' ')
const cleanRoles = (roles: readonly StoredTeamMember['roles'][number][]) => volunteerRoles.filter((r) => roles.includes(r))
const cleanOptional = (text: string | null | undefined) => text?.trim() || null

function normalizeInput(input: TeamMemberInput): TeamMemberInput {
  const name = cleanName(input.name)
  const problem = fullNameProblem(name)
  if (problem) throw new UserFacingError(problem)
  const since = cleanOptional(input.since)
  const activeUntil = cleanOptional(input.activeUntil)
  assertMemberDates({ since, activeUntil })
  return {
    name,
    roles: cleanRoles(input.roles),
    county: cleanOptional(input.county),
    since,
    onLeave: Boolean(input.onLeave),
    activeUntil,
  }
}

function assertUniqueActiveName(name: string, excludeId?: string) {
  const key = name.toLowerCase()
  const duplicate = currentMembers().find((m) => m.id !== excludeId && m.name.toLowerCase() === key)
  if (duplicate) {
    throw new UserFacingError(`A team member named ${duplicate.name} (${duplicate.id}) is already on the current list.`)
  }
}

export async function createTeamMember(input: TeamMemberInput) {
  assertAllowed(signedInUser, 'team.manage', rosterContext(signedInUser))
  const normalized = normalizeInput(input)
  await teamMemberStore.refresh()
  assertUniqueActiveName(normalized.name)
  return teamMemberStore.createAsync({
    ...normalized,
    graduateId: null,
    userId: null,
  })
}

export async function updateTeamMember(member: StoredTeamMember, input: TeamMemberInput) {
  assertAllowed(signedInUser, 'team.manage', rosterContext(signedInUser))
  await Promise.all([teamMemberStore.refresh(), beneficiaryStore.refresh()])
  const stored = teamMemberStore.get(member.id)
  if (!stored || stored.version !== member.version) throw new ConflictError(stored)
  if (stored.archivedAt) throw new UserFacingError('Restore this team member before editing them.')
  const normalized = normalizeInput(input)
  assertUniqueActiveName(normalized.name, stored.id)
  const caseload = caseloadOf(stored.name)
  if (normalized.name !== stored.name && caseload > 0)
    throw new MemberInUseError(
      `${stored.name} is case owner for ${counted(caseload, 'beneficiary', 'beneficiaries')[0]}. Reassign them before changing the name.`,
    )
  return teamMemberStore.updateAsync(stored.id, stored.version, normalized)
}

export async function archiveTeamMember(member: MemberRef, reason: string) {
  assertAllowed(signedInUser, 'team.manage', rosterContext(signedInUser))
  const cleanReason = reason.trim()
  if (!cleanReason) throw new UserFacingError('Give a reason for archiving this team member.')
  return teamMemberStore.archiveAsync(member.id, member.version, cleanReason)
}

export async function restoreTeamMember(member: MemberRef) {
  assertAllowed(signedInUser, 'team.manage', rosterContext(signedInUser))
  await teamMemberStore.refresh()
  const stored = teamMemberStore.get(member.id)
  if (!stored || stored.version !== member.version) throw new ConflictError(stored)
  if (!stored.archivedAt) throw new UserFacingError('This team member is not archived.')
  assertUniqueActiveName(stored.name, stored.id)
  return teamMemberStore.restoreAsync(stored.id, stored.version)
}

export async function deleteTeamMember(member: MemberRef) {
  assertAllowed(signedInUser, 'team.delete', rosterContext(signedInUser))
  const [current] = await Promise.all([teamMemberStore.refreshOne(member.id), beneficiaryStore.refresh(), eventStore.refresh(), taskStore.refresh()])
  if (!current || current.version !== member.version) throw new ConflictError(current)
  if (!current.archivedAt) throw new UserFacingError('Archive this team member before deleting them.')
  const holds = memberHolds(current)
  if (holds.length > 0)
    throw new MemberInUseError(`${current.name} still holds ${holds.join(', ')}. Reassign them before deleting.`)
  await teamMemberStore.removeAsync(current.id, current.version)
}
