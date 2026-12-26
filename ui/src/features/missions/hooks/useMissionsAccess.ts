import { organizationContext } from '@/lib/authContext'
import { can } from '@/lib/permissions'
import { useSignedInUser } from '@/lib/session'

/** What the pages offer this person. Each record says for itself what can be done with it, and the server decides again. */
export function useMissionsAccess() {
  const user = useSignedInUser()
  return { canCreate: can(user, 'event.edit', organizationContext()) }
}
