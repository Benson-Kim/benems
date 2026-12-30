import { actorHasOrgScope, can } from '@/lib/permissions'
import { useSignedInUser } from '@/lib/session'
import type { Scope } from '../api/types'

/** What the pages offer this person. The server decides again on every request. */
export function useSurveysAccess() {
  const user = useSignedInUser()
  const canManage = can(user, 'survey.manage')
  const coversEverything = actorHasOrgScope(user)
  return {
    canManage,
    /** What belongs to the whole organization is open to read for everyone who works on surveys, and changed by few. */
    canChange: ({ scope_type }: Pick<Scope, 'scope_type'>) => canManage && (coversEverything || scope_type !== 'ORGANIZATION'),
    canDownload: can(user, 'export.request'),
  }
}
