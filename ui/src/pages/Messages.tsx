import { Conversations } from '@/features/messages/Conversations'
import { MessageInbox } from '@/components/messages/MessageInbox'
import { isServerApiMode } from '@/lib/apiMode'
import { can } from '@/lib/permissions'
import { useSignedInUser } from '@/lib/session'

export function Messages() {
  const user = useSignedInUser()
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-ink">Messages</h1>
        <p className="text-sm text-ink-soft">
          {isServerApiMode
            ? 'Conversations with graduates in your schools.'
            : 'Notices about records you work on. Open one to go to the current version; access is checked when you open it.'}
        </p>
      </div>
      {isServerApiMode ? (
        <Conversations
          key={user.memberId}
          mailbox={{ kind: 'staff' }}
          canWrite={can(user, 'beneficiary.contact', { grantExpiresAt: user.grantExpiresAt })}
        />
      ) : (
        <MessageInbox recipientId={user.memberId} />
      )}
    </div>
  )
}
