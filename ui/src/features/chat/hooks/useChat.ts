import { useEffect, useMemo, useSyncExternalStore } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { useSignedInUser } from '@/lib/session'
import { currentChatSession, type ChatSession, type ChatSnapshot } from '../api/chatSession'
import { chatKeys } from '../api/keys'

export function useChatKeys() {
  const user = useSignedInUser()
  return useMemo(() => chatKeys(user), [user])
}

/** The conversations of the person signed in, and how they stand on this device. */
export function useChat(): ChatSnapshot & { session: ChatSession; ownId: string } {
  const { accountId } = useSignedInUser()
  const session = currentChatSession()
  const snapshot = useSyncExternalStore(session.subscribe, session.snapshot, session.snapshot)
  return { ...snapshot, session, ownId: accountId }
}

/** Reads again whatever a new message or a change of a room touches. Used once, by the page. */
export function useChatUpdates(): void {
  const client = useQueryClient()
  const keys = useChatKeys()
  const session = currentChatSession()
  useEffect(
    () =>
      session.watch((roomId) => {
        void client.invalidateQueries({ queryKey: keys.rooms })
        if (roomId === null) return
        void client.invalidateQueries({ queryKey: keys.allTrust })
        void client.invalidateQueries({ queryKey: keys.room(roomId) })
        void client.invalidateQueries({ queryKey: keys.messages(roomId) })
      }),
    [client, keys, session],
  )
}
