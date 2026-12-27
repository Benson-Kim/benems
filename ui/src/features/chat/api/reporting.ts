import { UserFacingError } from '@/lib/errors'
import { NotFoundError } from '@/lib/storeTypes'
import type { ShownMessage } from '../model/workerProtocol'
import type { ChatBridge } from '../workerBridge'
import type { ChatApi } from './chatApi'
import type { ReportReceipt } from './types'

export const NO_PROOF = 'no_proof'

export interface ReportDraft {
  /** The message to prove. Left out for a concern in the person's own words. */
  message: ShownMessage | null
  roomId: string | null
  userId: string | null
  notes: string
}

interface Tools {
  api: Pick<ChatApi, 'createReport'>
  ask: ChatBridge['ask']
}

export async function sendReport({ api, ask }: Tools, id: string, { message, roomId, userId, notes }: ReportDraft): Promise<ReportReceipt> {
  const proof = message && (await ask('proveMessage', { room_id: message.room_id, seq: message.seq }))
  return api.createReport({ id, room_id: roomId, proof, reported_user_id: proof ? null : userId, notes: notes.trim() }).catch((error: unknown) => {
    if (!proof || !(error instanceof NotFoundError)) throw error
    throw new UserFacingError(
      'The server no longer has this message, so what it said cannot be proven. You can still report it: the message is copied below. Check it, then send the report without proof.',
      { code: NO_PROOF },
    )
  })
}
