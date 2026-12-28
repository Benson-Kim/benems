import { can } from '@/lib/permissions'
import { useSignedInUser } from '@/lib/session'

/** What the pages offer this person. The server decides again on every request. */
export function useSurveysAccess() {
  const user = useSignedInUser()
  return { canManage: can(user, 'survey.manage'), canDownload: can(user, 'export.request') }
}
