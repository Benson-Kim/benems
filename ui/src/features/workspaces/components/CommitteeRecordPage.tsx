import { useParams } from 'react-router-dom'
import { PageHeading } from '@/components/records/PageHeading'
import { useWorkspace } from '../hooks/queries'
import { useSeat } from '../hooks/useSeat'
import { CommitteeCharterPage } from './CommitteeCharterPage'
import { CommitteeRosterPage } from './CommitteeRosterPage'

/** A committee as those who oversee it see it: what it is for and who is on it, never what it decides. */
export function CommitteeRecordPage() {
  const { workspaceId = '' } = useParams()
  const { data } = useWorkspace(workspaceId)
  const { canAppoint, canRemove, canArchive, accountId } = useSeat(null)
  return (
    <div className="space-y-8">
      <PageHeading title={data?.name ?? 'Committee'} back={{ to: '/committees', label: 'Committees' }} />
      <CommitteeCharterPage workspaceId={workspaceId} canArchive={canArchive} />
      <CommitteeRosterPage workspaceId={workspaceId} canAppoint={canAppoint && !data?.archived_at} canRemove={canRemove} isAccessAdministrator={canArchive} accountId={accountId} />
    </div>
  )
}
