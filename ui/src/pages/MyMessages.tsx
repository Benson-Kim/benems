import { PreviewAs } from '@/components/portal/PreviewAs'
import { MessageInbox } from '@/components/messages/MessageInbox'
import { noPortalGraduateMessage, usePortalGraduateState } from '@/lib/portal'

export function MyMessages() {
  const { graduates, graduateId, setGraduateId, canPreview } = usePortalGraduateState()

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-ink">My messages</h1>
          <p className="text-sm text-ink-soft">
            Notices from KenyaHELP about your scholarship applications and awards. Open one to see the latest version.
          </p>
        </div>
        <PreviewAs graduates={graduates} value={graduateId} onChange={setGraduateId} />
      </div>
      {graduateId ? (
        <MessageInbox key={graduateId} recipientId={graduateId} />
      ) : (
        <p className="text-sm text-ink-soft">{noPortalGraduateMessage(canPreview)}</p>
      )}
    </div>
  )
}
