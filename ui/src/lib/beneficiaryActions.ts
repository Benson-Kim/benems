import { observationCount } from './academicProgress'
import { beneficiaryAuthContext, beneficiaryStore, isBeneficiaryInActorScope, schoolAuthContext } from './beneficiaryList'
import { hasHiddenOpenSupportCases, openSupportCaseCount, purgeBeneficiaryProfile } from './beneficiaryProfileStore'
import { counted } from './counted'
import { purgeEducationBucket } from './educationStore'
import { UserFacingError } from './errors'
import { purgeFamilyState } from './familyStore'
import { ConflictError } from './mockStore'
import { assertAllowed, canAccessSection } from './permissions'
import { applicationCount, refreshScholarships } from './scholarships'
import { signedInUser } from './session'
import { purgeStatusHistory } from './statusHistory'
import { refreshSurveys, surveyCount } from './surveys'
import { teamMemberStore } from './teamMembers'
import { refreshTranscripts, transcriptCount } from './transcripts'

export class BeneficiaryInUseError extends UserFacingError {}

/** What still links a beneficiary to other records; refused unless the actor may see that beneficiary. */
export function beneficiaryHolds(id: string): string[] {
  const beneficiary = beneficiaryStore.get(id)
  if (!canAccessSection(signedInUser, 'Beneficiaries') || (beneficiary && !isBeneficiaryInActorScope(beneficiary))) {
    throw new UserFacingError('This beneficiary record is outside your access.')
  }
  const members = teamMemberStore.list().filter((m) => m.graduateId === id).length
  const openCases = openSupportCaseCount(id)
  return [
    ...counted(applicationCount(id), 'scholarship application', 'scholarship applications'),
    ...counted(observationCount(id), 'academic observation', 'academic observations'),
    ...counted(transcriptCount(id), 'uploaded transcript', 'uploaded transcripts'),
    ...counted(surveyCount(id), 'survey assignment', 'survey assignments'),
    ...counted(openCases, 'open support case', 'open support cases'),
    ...(hasHiddenOpenSupportCases(id) ? ['restricted records'] : []),
    ...counted(members, 'team member record', 'team member records'),
  ]
}

export async function deleteBeneficiary(id: string, version: number) {
  assertAllowed(signedInUser, 'beneficiary.delete', beneficiaryAuthContext(id))
  const [current] = await Promise.all([
    beneficiaryStore.refreshOne(id),
    teamMemberStore.refresh(),
    refreshScholarships(),
    refreshTranscripts(),
    refreshSurveys(),
  ])
  if (!current) throw new ConflictError(null)
  assertAllowed(signedInUser, 'beneficiary.delete', schoolAuthContext(current.school))
  if (current.version !== version) throw new ConflictError(current)
  if (!current.archivedAt) throw new UserFacingError('Archive this beneficiary before deleting them.')
  const holds = beneficiaryHolds(id)
  if (holds.length > 0) {
    const name = current.name ?? id
    throw new BeneficiaryInUseError(`${name} is still linked to ${holds.join(', ')}. Keep them archived instead.`)
  }
  await beneficiaryStore.removeAsync(id, version)
  purgeBeneficiaryProfile(id)
  purgeFamilyState(id)
  purgeEducationBucket(id)
  purgeStatusHistory(id)
}
