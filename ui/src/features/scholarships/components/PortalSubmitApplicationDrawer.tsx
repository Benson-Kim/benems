import type { PortalAccess, PortalApplication } from '../api/types'
import { usePortalMutations } from '../hooks/usePortalScholarships'
import { PortalDrawer } from './PortalDrawer'

interface Props {
  access: PortalAccess
  cacheId: string
  application: PortalApplication
  onClose: () => void
}

export function PortalSubmitApplicationDrawer({ access, cacheId, application, onClose }: Readonly<Props>) {
  const form = usePortalMutations(access, cacheId)
  return (
    <PortalDrawer
      title="Send your application"
      subtitle={`${application.cycle_label}, ${application.reference_code}`}
      action="Send to KenyaHELP"
      form={form}
      onSubmit={() => form.move(application, { action: 'SUBMIT' }, onClose)}
      onClose={onClose}
    >
      <p className="text-sm break-words text-ink">{application.course_label}</p>
      <p className="text-sm text-ink-soft">
        After you send it you cannot change it, unless KenyaHELP asks you for more information. You can still withdraw it before a decision.
      </p>
    </PortalDrawer>
  )
}
