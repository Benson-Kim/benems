// @vitest-environment node
import { expect, it } from 'vitest'
import { fromBase64, fromUtf8, toBase64, toHex } from '../model/bytes'
import { canonicalPayload, commitment, type MessagePayload } from '../model/franking'
import { entryHash, type KeyLogEntry } from '../model/keyLog'
import { talking, TestDevice } from './testing'

/**
 * Bytes written here and read by the server's own tests, so that the two sides cannot drift apart. After a change of
 * the format, run this file with VITE_SHARED_VECTORS=write and keep the result.
 */
const PLACE = '../../../../../api/tests/chat/written_by_the_browser.json'
const files = import.meta.glob<string>('../../../../../api/tests/chat/written_by_the_browser.json', { query: '?raw', import: 'default', eager: true })

interface Vectors {
  payload: MessagePayload
  payload_written: string
  opening: string
  commitment: string
  log_entry: Omit<KeyLogEntry, 'public_key_hex'>
  log_point: string
  log_previous: string
  log_hash: string
  wire: Record<string, string>
}

async function write(): Promise<Vectors> {
  const { server, one, two, roomId } = await talking()
  const three = await TestDevice.added(server)
  const four = await TestDevice.added(server)
  await one.followLog()
  const invited = await three.onePackage()
  const added = await one.worker.answer('change', { room_id: roomId, add: [invited, await four.onePackage()], remove: [1] })
  const message = await one.write(roomId, 'Good morning')
  const rejoined = await two.worker.answer('rejoin', { room_id: roomId, group_info: server.room(roomId).groupInfo })
  const files = [{ attachment_id: crypto.randomUUID(), plaintext_sha256: 'a'.repeat(64), ciphertext_sha256: 'b'.repeat(64), file_key_b64: toBase64(new Uint8Array(32)), file_iv_b64: toBase64(new Uint8Array(12)) }]
  const payload: MessagePayload = {
    room_id: roomId,
    epoch: 7,
    sender_user_id: one.userId,
    sender_device_id: one.deviceId,
    text: 'Habari "yako"? \\ / \u0000\u001f\u007f\b\t\n\f\r \u2028 é e\u0301 🌍 <b>&</b>',
    attachments: files,
  }
  const frankingKey = crypto.getRandomValues(new Uint8Array(32))
  const { entry_hash, public_key_hex, ...entry } = server.log[1]
  return {
    payload,
    payload_written: fromUtf8(canonicalPayload(payload)),
    opening: toBase64(frankingKey),
    commitment: toBase64(await commitment(frankingKey, canonicalPayload(payload))),
    log_entry: entry,
    log_point: public_key_hex,
    log_previous: server.log[0].entry_hash,
    log_hash: entry_hash,
    wire: {
      written_at: new Date().toISOString(),
      room_id: roomId,
      opener_user_id: one.userId,
      opener_device_id: one.deviceId,
      opener_point: server.log[0].public_key_hex,
      other_user_id: two.userId,
      other_device_id: two.deviceId,
      other_point: server.log[1].public_key_hex,
      added_user_id: three.userId,
      added_device_id: three.deviceId,
      added_point: server.log[2].public_key_hex,
      log_head: toBase64(new Uint8Array([...new Uint8Array(7), server.log.length, ...fromBase64(server.log[3].entry_hash)])),
      key_package: invited.package,
      member_commit: added.wire,
      member_group_info: added.group_info,
      welcome: added.welcome ?? '',
      message: message.wire,
      message_id: message.id,
      message_commitment: message.commitment,
      rejoin_commit: rejoined.wire,
      rejoin_group_info: rejoined.group_info,
    },
  }
}

/** The name is held in a value because the types of this app describe a browser, which has no files. */
async function save(text: string): Promise<void> {
  const name = 'node:fs/promises'
  const { writeFile } = (await import(/* @vite-ignore */ name)) as { writeFile: (place: URL, text: string) => Promise<void> }
  await writeFile(new URL(PLACE, import.meta.url), text)
}

it('writes the same bytes the server was tested with', async () => {
  let text = files[PLACE]
  if (import.meta.env.VITE_SHARED_VECTORS === 'write') {
    text = `${JSON.stringify(await write(), null, 2)}\n`
    await save(text)
  }
  const vectors = JSON.parse(text) as Vectors
  const written = canonicalPayload(vectors.payload)
  expect(fromUtf8(written)).toBe(vectors.payload_written)
  expect(toBase64(await commitment(fromBase64(vectors.opening), written))).toBe(vectors.commitment)
  expect(toBase64(await entryHash(fromBase64(vectors.log_previous), { ...vectors.log_entry, public_key_hex: vectors.log_point }))).toBe(vectors.log_hash)
  expect(toHex(fromBase64(vectors.log_hash))).toHaveLength(64)
})
