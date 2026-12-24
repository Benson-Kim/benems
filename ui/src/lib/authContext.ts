import { beneficiaryStore } from './beneficiaryList'
import { UserFacingError } from './errors'
import { actorHasOrgScope, canAccessSection, isSchoolInActorScope, type AuthorizationContext } from './permissions'
import { signedInUser } from './session'

/** The signed-in actor's grant expiry, for actions with no narrower scope. */
export const grantContext = (): AuthorizationContext => ({ grantExpiresAt: signedInUser.grantExpiresAt })

/** A new event or mission belongs to no event scope yet, so only organization-wide authority may create one. */
export const organizationContext = (): AuthorizationContext => ({ requiredScope: { kind: 'ORGANIZATION' }, grantExpiresAt: signedInUser.grantExpiresAt })

/** Context for a record that belongs to one event or mission: EVENT scope plus grant expiry. */
export const eventContext = (eventId: string, extra: AuthorizationContext = {}): AuthorizationContext => ({
  requiredScope: { kind: 'EVENT', eventId: typeof eventId === 'string' ? eventId.trim() : '' },
  grantExpiresAt: signedInUser.grantExpiresAt,
  ...extra,
})

/** Navigation sections whose access a read can be granted through. */
export type ReadSection = 'Dashboard' | 'Beneficiaries' | 'Education' | 'Events' | 'Team' | 'Schools' | 'Reports'

/** True when the signed-in actor can open at least one of `sections`. */
export function canReadVia(sections: readonly ReadSection[]): boolean {
  return sections.some((section) => canAccessSection(signedInUser, section))
}

/** Explicit fetches refuse loudly; badge counts and lookups use `canReadVia` and return empty instead. */
export function assertCanReadVia(sections: readonly ReadSection[]): void {
  if (!canReadVia(sections)) throw new UserFacingError('You do not have access to these records.')
}

/** True when a record at `schoolName` is inside the signed-in actor's scope (organization scope sees every school). */
export function schoolIsReadable(schoolName: string): boolean {
  return actorHasOrgScope(signedInUser) || isSchoolInActorScope(signedInUser, schoolName)
}

/** Rows readable through one of `sections`, narrowed to the actor's school scope; empty without section access. */
export function readableRows<T>(
  sections: readonly ReadSection[],
  rows: readonly T[],
  schoolOf: (row: T) => string,
): T[] {
  if (!canReadVia(sections)) return []
  if (actorHasOrgScope(signedInUser)) return [...rows]
  return rows.filter((row) => isSchoolInActorScope(signedInUser, schoolOf(row)))
}

/** A record at `schoolName` is readable through one of `sections` and inside the actor's school scope. */
export function canReadRecordAt(sections: readonly ReadSection[], schoolName: string): boolean {
  return canReadVia(sections) && schoolIsReadable(schoolName)
}

/** A beneficiary's records are readable through one of `sections` and their school is in scope; unknown ids are not. */
export function canReadBeneficiaryVia(sections: readonly ReadSection[], beneficiaryId: string): boolean {
  const id = typeof beneficiaryId === 'string' ? beneficiaryId.trim() : ''
  const beneficiary = id ? beneficiaryStore.get(id) : null
  return Boolean(beneficiary) && canReadRecordAt(sections, beneficiary?.school ?? '')
}

/** An event or mission is readable with Events access and either organization scope or an EVENT scope naming it. */
export function eventIsReadable(eventId: string): boolean {
  const id = typeof eventId === 'string' ? eventId.trim() : ''
  if (!id || !canReadVia(['Events'])) return false
  if (actorHasOrgScope(signedInUser)) return true
  return signedInUser.scope.some((s) => s.kind === 'EVENT' && s.eventId.trim() === id)
}
