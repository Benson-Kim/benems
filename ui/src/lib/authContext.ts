import type { AuthorizationContext } from './permissions'
import { signedInUser } from './session'

/** The signed-in actor's grant expiry, for actions with no narrower scope. */
export const grantContext = (): AuthorizationContext => ({ grantExpiresAt: signedInUser.grantExpiresAt })

/** Context for a record that belongs to one event or mission: EVENT scope plus grant expiry. */
export const eventContext = (eventId: string, extra: AuthorizationContext = {}): AuthorizationContext => ({
  requiredScope: { kind: 'EVENT', eventId: typeof eventId === 'string' ? eventId.trim() : '' },
  grantExpiresAt: signedInUser.grantExpiresAt,
  ...extra,
})
