import { describe, expect, it, vi } from 'vitest'
import { NotFoundError } from '@/lib/storeTypes'
import { inWords, MAX_NOTES } from '../model/words'
import type { ShownMessage } from '../model/workerProtocol'
import type { ChatBridge } from '../workerBridge'
import { NO_PROOF, sendReport } from './reporting'

const message: ShownMessage = {
  id: 'm-1', room_id: 'r-1', seq: 4, sent_at: '2026-12-26T09:00:00Z', sender_user_id: 'a-2', sender_device_id: 'd-2', text: 'Tell nobody', files: [], refused: null,
}
const ask = vi.fn(() => Promise.resolve({ envelope_id: 'm-1' })) as unknown as ChatBridge['ask']
const receipt = { id: 'x', message_was_proven: false, has_custodian: true }

describe('reporting a message', () => {
  it('offers to go on without proof when the server no longer has the message', async () => {
    const api = { createReport: vi.fn().mockRejectedValueOnce(new NotFoundError()).mockResolvedValueOnce(receipt) }
    const draft = { roomId: 'r-1', userId: null, notes: 'It frightened me' }
    await expect(sendReport({ api, ask }, 'one', { ...draft, message })).rejects.toMatchObject({ code: NO_PROOF })
    const notes = inWords(message, draft.notes)
    await expect(sendReport({ api, ask }, 'two', { ...draft, message: null, userId: message.sender_user_id, notes })).resolves.toEqual(receipt)
    expect(api.createReport).toHaveBeenLastCalledWith({ id: 'two', room_id: 'r-1', proof: null, reported_user_id: 'a-2', notes })
    expect(notes).toContain('Tell nobody')
    expect(notes).toContain('It frightened me')
  })

  it('does not take a conversation that is closed to somebody for a lost message', async () => {
    const api = { createReport: vi.fn().mockRejectedValue(new NotFoundError()) }
    const sent = sendReport({ api, ask }, 'one', { message: null, roomId: 'r-1', userId: null, notes: 'Something happened' })
    await expect(sent).rejects.toBeInstanceOf(NotFoundError)
  })

  it('shortens the message, and not what the person wrote, to fit', () => {
    const words = inWords({ ...message, text: 'm'.repeat(10_000) }, 'o'.repeat(3000))
    expect(words.length).toBeLessThanOrEqual(MAX_NOTES)
    expect(words).toContain('…')
    expect(words.endsWith('o'.repeat(3000))).toBe(true)
    expect(inWords(message, 'o'.repeat(MAX_NOTES))).toBe('o'.repeat(MAX_NOTES))
  })
})
