import { useEffect, useState, useSyncExternalStore } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { useChat } from '@/features/chat'
import { callApi } from '../api/callApi'
import { callConnection, type CallConnection, type CallSnapshot } from '../api/callConnection'
import { openMedia } from '../api/media'
import type { Call } from '../api/types'
import { isEncrypted } from '../model/words'
import { canProtectMedia, startMediaCrypto } from '../workerBridge'
import { keepCall, useCallKeys } from './useCalls'

/** This device's connection to one call. It ends with the page that shows it. */
export function useCallConnection(call: Call, deviceId: string): CallSnapshot & { connection: CallConnection; canJoin: boolean } {
  const client = useQueryClient()
  const keys = useCallKeys()
  const { session } = useChat()
  const [connection] = useState(() =>
    callConnection(call.id, call.room_id, {
      api: callApi,
      chat: session,
      crypto: startMediaCrypto,
      media: openMedia,
      deviceId,
      isProtected: isEncrypted(call),
      onChanged: (next) => {
        if (next) keepCall(client, keys, next)
        else void client.invalidateQueries({ queryKey: keys.all })
      },
    }),
  )
  const snapshot = useSyncExternalStore(connection.subscribe, connection.snapshot, connection.snapshot)
  useEffect(() => () => void connection.leave(), [connection])
  return { ...snapshot, connection, canJoin: !isEncrypted(call) || canProtectMedia() }
}
