import { PreviewAs } from '@/components/portal/PreviewAs'
import { Conversations } from '@/features/messages/Conversations'
import { MessageInbox } from '@/components/messages/MessageInbox'
import { isServerApiMode } from '@/lib/apiMode'
import { useOwnGraduateId, usePortalGraduateState } from '@/lib/portal'
import { useSignedInUser } from '@/lib/session'

export function MyMessages() {
  const { graduates, graduateId, setGraduateId, emptyMessage } = usePortalGraduateState()
  const isOwn = useOwnGraduateId(useSignedInUser().memberId) === graduateId

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-ink">My messages</h1>
          <p className="text-sm text-ink-soft">
            {isServerApiMode
              ? 'Your conversations with KenyaHELP staff.'
              : 'Notices from KenyaHELP about your scholarship applications and awards. Open one to see the latest version.'}
          </p>
        </div>
        <PreviewAs graduates={graduates} value={graduateId} onChange={setGraduateId} />
      </div>
      {graduateId && isServerApiMode ? (
        <Conversations key={graduateId} mailbox={isOwn ? { kind: 'own' } : { kind: 'staff', beneficiaryId: graduateId }} canWrite={isOwn} />
      ) : graduateId ? (
        <MessageInbox key={graduateId} recipientId={graduateId} />
      ) : (
        <p className="text-sm text-ink-soft">{emptyMessage}</p>
      )}
    </div>
  )
}
