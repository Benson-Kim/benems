import type { PortalAccess, PortalApplication } from '../api/types'
import { usePortalMutations } from '../hooks/usePortalScholarships'
import { checklistLabel, HAND_IN } from '../model/enums'
import { PortalDrawer } from './PortalDrawer'

interface Props {
  access: PortalAccess
  cacheId: string
  application: PortalApplication
  onClose: () => void
}

export function PortalSubmitApplicationDrawer({ access, cacheId, application, onClose }: Readonly<Props>) {
  const form = usePortalMutations(access, cacheId)
  const waiting = application.checklist.filter((item) => item.status === 'PENDING').map((item) => checklistLabel(item.item_key))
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
      {waiting.length > 0 && (
        <p className="text-sm text-ink">
          Still waiting for: {waiting.join(', ')}. {HAND_IN} You can send your application before that.
        </p>
      )}
      <p className="text-sm text-ink-soft">
        After you send it you cannot change it, unless KenyaHELP asks you for more information. You can still withdraw it before a decision.
      </p>
    </PortalDrawer>
  )
}
