import { MessageInbox } from '@/components/messages/MessageInbox'
import { useSignedInUser } from '@/lib/session'

export function Messages() {
  const user = useSignedInUser()
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-ink">Messages</h1>
        <p className="text-sm text-ink-soft">
          Notices about records you work on. Open one to go to the current version; access is checked when you open it.
        </p>
      </div>
      <MessageInbox recipientId={user.memberId} />
    </div>
  )
}
