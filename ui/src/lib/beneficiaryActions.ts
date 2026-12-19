import { observationCount } from './academicProgress'
import { beneficiaryStore } from './beneficiaryList'
import { counted } from './counted'
import { UserFacingError } from './errors'
import { applicationCount } from './scholarships'
import { teamMemberStore } from './teamMembers'

export class BeneficiaryInUseError extends UserFacingError {}

export function beneficiaryHolds(id: string): string[] {
  const members = teamMemberStore.list().filter((m) => m.graduateId === id).length
  return [
    ...counted(applicationCount(id), 'scholarship application', 'scholarship applications'),
    ...counted(observationCount(id), 'academic observation', 'academic observations'),
    ...counted(members, 'team member record', 'team member records'),
  ]
}

export async function deleteBeneficiary(id: string, version: number) {
  const holds = beneficiaryHolds(id)
  if (holds.length > 0) {
    const name = beneficiaryStore.get(id)?.name ?? id
    throw new BeneficiaryInUseError(`${name} is still linked to ${holds.join(', ')}. Keep them archived instead.`)
  }
  beneficiaryStore.remove(id, version)
}
