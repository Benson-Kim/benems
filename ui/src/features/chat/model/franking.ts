import { copyOf, fromUtf8, join, sameBytes, utf8, type Bytes } from './bytes'

/**
 * What a chat message carries inside its encryption: a one-time key and the exact text it commits to. The commitment
 * travels outside, so a recipient who reports the message can prove later what it said.
 */
export interface SentFile {
  attachment_id: string
  plaintext_sha256: string
  ciphertext_sha256: string
  file_key_b64: string
  file_iv_b64: string
}

export interface MessagePayload {
  room_id: string
  epoch: number
  sender_user_id: string
  sender_device_id: string
  text: string
  attachments: SentFile[]
}

const LABEL = utf8('benems-frank-commit-v1')
const MAGIC = utf8('BMF1')
const KEY_BYTES = 32
/** The server takes a report of nothing longer, so nothing longer is written or shown. */
export const MAX_TEXT = 10_000
export const MOST_FILES = 10

type Json = string | number | readonly Json[] | { readonly [name: string]: Json }

/** RFC 8785 for what a payload may hold. The server writes the same bytes, so both work out the same commitment. */
export function canonicalJson(value: Json): string {
  if (typeof value === 'string') {
    if (/\p{Surrogate}/u.test(value)) throw new Error('The text holds half a character.')
    return JSON.stringify(value)
  }
  if (typeof value === 'number') {
    if (!Number.isSafeInteger(value) || value < 0) throw new Error('Only whole numbers have one written form here.')
    return String(value)
  }
  if (Array.isArray(value)) return `[${value.map(canonicalJson).join(',')}]`
  const fields = value as { readonly [name: string]: Json }
  return `{${Object.keys(fields)
    .sort()
    .map((name) => `${JSON.stringify(name)}:${canonicalJson(fields[name])}`)
    .join(',')}}`
}

/** Named field by field, so nothing else an object happens to hold gets in. */
export const canonicalPayload = (payload: MessagePayload): Bytes =>
  utf8(
    canonicalJson({
      room_id: payload.room_id,
      epoch: payload.epoch,
      sender_user_id: payload.sender_user_id,
      sender_device_id: payload.sender_device_id,
      text: payload.text,
      attachments: payload.attachments.map((file) => ({
        attachment_id: file.attachment_id,
        plaintext_sha256: file.plaintext_sha256,
        ciphertext_sha256: file.ciphertext_sha256,
        file_key_b64: file.file_key_b64,
        file_iv_b64: file.file_iv_b64,
      })),
    }),
  )

export async function commitment(frankingKey: Bytes, payload: Uint8Array): Promise<Bytes> {
  if (frankingKey.length !== KEY_BYTES) throw new Error('A franking key has 32 bytes.')
  const key = await crypto.subtle.importKey('raw', frankingKey, { name: 'HMAC', hash: 'SHA-256' }, false, ['sign'])
  return new Uint8Array(await crypto.subtle.sign('HMAC', key, join(LABEL, payload)))
}

export const packMessage = (frankingKey: Uint8Array, payload: Uint8Array): Bytes => join(MAGIC, frankingKey, payload)

const HEX = /^[0-9a-f]{64}$/
const ID = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/
/** The one way to write 32 and 12 bytes. A report with any other would be refused. */
const BYTES_32 = /^[A-Za-z0-9+/]{42}[AEIMQUYcgkosw048]=$/
const BYTES_12 = /^[A-Za-z0-9+/]{16}$/
const isText = (value: unknown): value is string => typeof value === 'string'

function isSentFile(value: unknown): value is SentFile {
  const file = value as Partial<SentFile> | null
  return (
    typeof file === 'object' &&
    file !== null &&
    isText(file.attachment_id) &&
    ID.test(file.attachment_id) &&
    isText(file.plaintext_sha256) &&
    HEX.test(file.plaintext_sha256) &&
    isText(file.ciphertext_sha256) &&
    HEX.test(file.ciphertext_sha256) &&
    isText(file.file_key_b64) &&
    BYTES_32.test(file.file_key_b64) &&
    isText(file.file_iv_b64) &&
    BYTES_12.test(file.file_iv_b64)
  )
}

function isPayload(value: unknown): value is MessagePayload {
  const payload = value as Partial<MessagePayload> | null
  return (
    typeof payload === 'object' &&
    payload !== null &&
    isText(payload.room_id) &&
    typeof payload.epoch === 'number' &&
    isText(payload.sender_user_id) &&
    isText(payload.sender_device_id) &&
    isText(payload.text) &&
    // Counted in whole characters, as the server counts
    [...payload.text].length <= MAX_TEXT &&
    Array.isArray(payload.attachments) &&
    payload.attachments.length <= MOST_FILES &&
    payload.attachments.every(isSentFile)
  )
}

/** Null unless the bytes are exactly the canonical form of something the server takes a report of. */
export function unpackMessage(bytes: Uint8Array): { frankingKey: Bytes; written: Bytes; payload: MessagePayload } | null {
  if (bytes.length <= MAGIC.length + KEY_BYTES || !sameBytes(bytes.subarray(0, MAGIC.length), MAGIC)) return null
  const written = copyOf(bytes.subarray(MAGIC.length + KEY_BYTES))
  try {
    const payload: unknown = JSON.parse(fromUtf8(written))
    if (!isPayload(payload) || !sameBytes(canonicalPayload(payload), written)) return null
    return { frankingKey: copyOf(bytes.subarray(MAGIC.length, MAGIC.length + KEY_BYTES)), written, payload }
  } catch {
    return null
  }
}
