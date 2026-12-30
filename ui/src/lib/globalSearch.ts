import { isServerApiMode } from './apiMode'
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

export type SearchGroup = 'Pages' | 'Beneficiaries' | 'Events' | 'Schools'

/** What the global search finds for this person. The server finds no events or schools by name yet. */
export function searchGroups(actor: Actor): SearchGroup[] {
  const groups: SearchGroup[] = ['Pages']
  if (canAccessSection(actor, 'Beneficiaries')) groups.push('Beneficiaries')
  if (isServerApiMode) return groups
  if (canAccessSection(actor, 'Events')) groups.push('Events')
  if (canAccessSection(actor, 'Schools')) groups.push('Schools')
  return groups
}

/** "pages, beneficiaries and events" */
export function searchedWords(actor: Actor): string {
  const words = searchGroups(actor).map((group) => group.toLowerCase())
  const last = words.pop()
  return words.length > 0 ? `${words.join(', ')} and ${last}` : `${last}`
}
