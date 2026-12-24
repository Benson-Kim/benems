import { serverRequest } from '@/lib/apiClient'
import { getPage, seg, withQuery, type CursorPage } from '@/lib/serverRecords'

/** Whose conversations are shown: the signed-in graduate's own, or those staff may read. */
export type Mailbox = { kind: 'own' } | { kind: 'staff'; beneficiaryId?: string }

export interface Thread {
  id: string
  beneficiary_id: string
  beneficiary_name: string
  subject: string
  created_at: string
  last_message_at: string
  /** Only on a graduate's own conversations. */
  is_unread?: boolean
  archived_at?: string | null
}

export interface ThreadMessage {
  id: string
  from_staff: boolean
  author_name: string
  is_mine: boolean
  body: string
  created_at: string
}

export interface Conversation extends CursorPage<ThreadMessage> {
  thread: Thread
}

export const maxSubject = 150
export const maxBody = 4000

const root = (mailbox: Mailbox) => (mailbox.kind === 'own' ? '/me/threads' : '/threads')

export const fetchThreads = (mailbox: Mailbox, archived: boolean, cursor: string | null, signal?: AbortSignal) =>
  getPage<Thread>(root(mailbox), mailbox.kind === 'own' ? { archived, cursor } : { beneficiary_id: mailbox.beneficiaryId, cursor }, signal)

export const fetchConversation = (mailbox: Mailbox, threadId: string, cursor: string | null, signal?: AbortSignal) =>
  serverRequest<Conversation>(withQuery(`${root(mailbox)}/${seg(threadId)}`, { cursor }), { signal })

/** The graduate is named only by staff; a graduate always writes in their own mailbox. */
export const startThread = (mailbox: Mailbox, message: { subject: string; body: string; beneficiaryId: string }, idempotencyKey: string) =>
  serverRequest<Thread>(root(mailbox), {
    method: 'POST',
    idempotencyKey,
    body: {
      subject: message.subject.trim(),
      body: message.body.trim(),
      ...(mailbox.kind === 'staff' ? { beneficiary_id: message.beneficiaryId } : {}),
    },
  })

export const postMessage = (mailbox: Mailbox, threadId: string, body: string, idempotencyKey: string) =>
  serverRequest<ThreadMessage>(`${root(mailbox)}/${seg(threadId)}/messages`, { method: 'POST', idempotencyKey, body: { body: body.trim() } })

export const changeInbox = (threadId: string, change: { last_read_message_id?: string | null; archived?: boolean }, idempotencyKey?: string) =>
  serverRequest<unknown>(`/me/threads/${seg(threadId)}`, { method: 'PATCH', body: change, idempotencyKey })
