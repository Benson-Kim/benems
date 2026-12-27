// @vitest-environment node
import { describe, expect, it } from 'vitest'
import { decodeHeader, encodeHeader, frameKey, open, seal, type Bytes } from './sframe'

const hex = (bytes: Uint8Array) => Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('')
const unhex = (text: string): Bytes => Uint8Array.from(text.match(/../g) ?? [], (pair) => Number.parseInt(pair, 16))
const MOST = (1n << 64n) - 1n

describe('the header', () => {
  it.each([
    [0n, 0n, '00'],
    [0n, 1n, '01'],
    [0n, 0xffn, '08ff'],
    [0n, 0x100n, '090100'],
    [0xffn, 0n, '80ff'],
    [0x100n, 0n, '900100'],
    [0xffffn, 0xffffn, '99ffffffff'],
    [MOST, MOST, `ff${'ff'.repeat(16)}`],
  ])('of key %d and counter %d is %s', (kid, ctr, bytes) => {
    expect(hex(encodeHeader(kid, ctr))).toBe(bytes)
    expect(decodeHeader(unhex(`${bytes}aabb`))).toEqual({ kid, ctr, size: bytes.length / 2 })
  })

  it('that ends too early is none', () => {
    for (const bytes of ['', '08', '99ffff', '80']) expect(decodeHeader(unhex(bytes))).toBeNull()
  })
})

describe('the published example of AES-128-GCM', () => {
  const kid = 0x123n
  const ctr = 0x4567n
  const metadata = unhex('4945544620534672616d65205747')
  const plain = unhex('64726166742d696574662d736672616d652d656e63')
  const sealed = '9901234567b7412c2513a1b66dbb48841bbaf17f598751176ad847681a69c6d0b091c07018ce4adb34eb'
  const base = (usages: KeyUsage[] = ['deriveKey', 'deriveBits']) =>
    crypto.subtle.importKey('raw', unhex('000102030405060708090a0b0c0d0e0f'), 'HKDF', false, usages)

  it('gives the same key and salt', async () => {
    const info = (text: string) => new Uint8Array([...new TextEncoder().encode(text), ...unhex('00000000000001230004')])
    const bits = async (text: string, length: number) =>
      hex(new Uint8Array(await crypto.subtle.deriveBits({ name: 'HKDF', hash: 'SHA-256', salt: new Uint8Array(), info: info(text) }, await base(), length)))
    expect(await bits('SFrame 1.0 Secret key ', 128)).toBe('d34f547f4ca4f9a7447006fe7fcbf768')
    const { salt, key } = await frameKey(await base(), kid)
    expect(hex(salt)).toBe('75234edefe07819026751816')
    expect(key.extractable).toBe(false)
  })

  it('seals and opens the same bytes', async () => {
    const key = await frameKey(await base(), kid)
    expect(hex(await seal(key, ctr, metadata, plain))).toBe(sealed)
    const bytes = unhex(sealed)
    const header = decodeHeader(bytes)
    if (!header) throw new Error('No header.')
    expect(hex(await open(key, header, metadata, bytes))).toBe(hex(plain))
  })

  it('refuses a frame whose readable part was changed', async () => {
    const key = await frameKey(await base(), kid)
    const bytes = unhex(sealed)
    const header = decodeHeader(bytes)
    if (!header) throw new Error('No header.')
    await expect(open(key, header, metadata.slice(1), bytes)).rejects.toThrow()
  })
})
