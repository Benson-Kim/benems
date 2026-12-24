import { canAccessSection, isSchoolInActorScope, type Actor } from './permissions'

interface SearchableBeneficiary {
  archivedAt?: string | null
  school: string
}

/**
 * Beneficiaries the global search may list: the actor needs the Beneficiaries section and the record's
 * school in scope. Scope is checked on the record alone, so roles without the Schools section
 * (mentors, safeguarding staff) still find the beneficiaries they are assigned to.
 */
export function beneficiariesInSearchScope<T extends SearchableBeneficiary>(actor: Actor, records: readonly T[]): T[] {
  if (!canAccessSection(actor, 'Beneficiaries')) return []
  return records.filter((b) => !b.archivedAt && isSchoolInActorScope(actor, b.school))
}
