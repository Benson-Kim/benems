/** One frame sealed as RFC 9605 says, under its suite 0x0004: AES-128-GCM with SHA-256 and a tag of 16 bytes. */

export type Bytes = Uint8Array<ArrayBuffer>

const SUITE = 0x0004
export const TAG_SIZE = 16
/** One byte that says how long the two numbers after it are, and at most eight bytes for each. */
export const LONGEST_HEADER = 17
const LARGEST = (1n << 64n) - 1n
const FITS_IN_THREE_BITS = 7n

const encoder = new TextEncoder()

/** The number with the most significant byte first, and no more bytes than it needs. */
function shortest(value: bigint): number[] {
  const bytes: number[] = []
  for (let left = value; left > 0n; left >>= 8n) bytes.unshift(Number(left & 0xffn))
  return bytes
}

const written = (value: bigint) => {
  if (value < 0n || value > LARGEST) throw new RangeError('A header holds numbers of at most 64 bits.')
  if (value <= FITS_IN_THREE_BITS) return { bits: Number(value), rest: [] }
  const rest = shortest(value)
  return { bits: 8 | (rest.length - 1), rest }
}

export function encodeHeader(kid: bigint, ctr: bigint): Bytes {
  const key = written(kid)
  const counter = written(ctr)
  return Uint8Array.of((key.bits << 4) | counter.bits, ...key.rest, ...counter.rest)
}

export interface Header {
  kid: bigint
  ctr: bigint
  size: number
}

/** Null when the bytes end before the header does. */
export function decodeHeader(bytes: Uint8Array): Header | null {
  if (bytes.length === 0) return null
  let size = 1
  const read = (bits: number): bigint | null => {
    if (!(bits & 8)) return BigInt(bits)
    const end = size + (bits & 7) + 1
    if (end > bytes.length) return null
    let value = 0n
    for (; size < end; size += 1) value = (value << 8n) | BigInt(bytes[size])
    return value
  }
  const kid = read(bytes[0] >> 4)
  const ctr = kid === null ? null : read(bytes[0] & 15)
  return kid === null || ctr === null ? null : { kid, ctr, size }
}

export interface FrameKey {
  kid: bigint
  key: CryptoKey
  salt: Bytes
}

function label(text: string, kid: bigint): Bytes {
  const words = encoder.encode(text)
  const bytes = new Uint8Array(words.length + 10)
  bytes.set(words)
  const view = new DataView(bytes.buffer)
  view.setBigUint64(words.length, kid)
  view.setUint16(words.length + 8, SUITE)
  return bytes
}

/** `base` is what the group agreed on for one sender, imported for HKDF. */
export async function frameKey(base: CryptoKey, kid: bigint): Promise<FrameKey> {
  const from = (text: string) => ({ name: 'HKDF', hash: 'SHA-256', salt: new Uint8Array(), info: label(text, kid) })
  const [key, salt] = await Promise.all([
    crypto.subtle.deriveKey(from('SFrame 1.0 Secret key '), base, { name: 'AES-GCM', length: 128 }, false, ['encrypt', 'decrypt']),
    crypto.subtle.deriveBits(from('SFrame 1.0 Secret salt '), base, 96),
  ])
  return { kid, key, salt: new Uint8Array(salt) }
}

function nonceFor(salt: Bytes, ctr: bigint): Bytes {
  const nonce = salt.slice()
  const view = new DataView(nonce.buffer)
  view.setBigUint64(4, view.getBigUint64(4) ^ ctr)
  return nonce
}

function join(...parts: readonly Uint8Array[]): Bytes {
  const joined = new Uint8Array(parts.reduce((size, part) => size + part.length, 0))
  let at = 0
  for (const part of parts) {
    joined.set(part, at)
    at += part.length
  }
  return joined
}

const how = (salt: Bytes, ctr: bigint, header: Uint8Array, clear: Uint8Array) => ({
  name: 'AES-GCM',
  iv: nonceFor(salt, ctr),
  additionalData: join(header, clear),
  tagLength: TAG_SIZE * 8,
})

/**
 * The header, the sealed words and the tag. `clear` stays readable beside them and is bound to them.
 * The same `ctr` must never be used twice under one key.
 */
export async function seal({ kid, key, salt }: FrameKey, ctr: bigint, clear: Uint8Array, secret: Bytes): Promise<Bytes> {
  const header = encodeHeader(kid, ctr)
  return join(header, new Uint8Array(await crypto.subtle.encrypt(how(salt, ctr, header, clear), key, secret)))
}

/** Rejects when anything was changed on the way. */
export async function open({ key, salt }: FrameKey, { ctr, size }: Header, clear: Uint8Array, sealed: Bytes): Promise<Bytes> {
  const header = sealed.subarray(0, size)
  return new Uint8Array(await crypto.subtle.decrypt(how(salt, ctr, header, clear), key, sealed.subarray(size)))
}
