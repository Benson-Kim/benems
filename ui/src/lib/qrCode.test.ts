import { describe, expect, it } from 'vitest'
import { blockLayout, encodeQr, maskApplies, rsRemainder, type QrCode } from './qrCode'

/** Reads a QR symbol back to its text: unmask, zigzag read, de-interleave, check each block's ECC, parse byte mode. */
function decode(qr: QrCode): string {
  const { size, modules, isFunction, mask, version } = qr
  const bits: number[] = []
  for (let right = size - 1; right >= 1; right -= 2) {
    if (right === 6) right = 5
    for (let vert = 0; vert < size; vert++) {
      for (let j = 0; j < 2; j++) {
        const x = right - j
        const y = ((right + 1) & 2) === 0 ? size - 1 - vert : vert
        if (!isFunction[y][x]) bits.push((modules[y][x] !== maskApplies(mask, x, y)) ? 1 : 0)
      }
    }
  }
  const { numBlocks, eccPerBlock, rawCodewords } = blockLayout(version)
  const codewords: number[] = []
  for (let i = 0; i + 8 <= rawCodewords * 8; i += 8) codewords.push(bits.slice(i, i + 8).reduce((a, b) => (a << 1) | b, 0))

  const numShort = numBlocks - (rawCodewords % numBlocks)
  const shortLen = Math.floor(rawCodewords / numBlocks)
  const blocks: number[][] = Array.from({ length: numBlocks }, () => [])
  let k = 0
  for (let i = 0; i < shortLen + 1; i++) {
    for (let j = 0; j < numBlocks; j++) {
      // Short blocks have no codeword at the position where long blocks carry their extra data byte
      if (j < numShort && i === shortLen - eccPerBlock) {
        blocks[j].push(-1)
        continue
      }
      blocks[j].push(codewords[k++])
    }
  }
  const data: number[] = []
  blocks.forEach((block, j) => {
    const dataLen = shortLen - eccPerBlock + (j < numShort ? 0 : 1)
    const filled = block.filter((b) => b !== -1)
    const part = filled.slice(0, dataLen)
    expect(rsRemainder(part, eccPerBlock)).toEqual(filled.slice(dataLen))
    data.push(...part)
  })

  const stream = data.flatMap((byte) => Array.from({ length: 8 }, (_, i) => (byte >>> (7 - i)) & 1))
  const read = (from: number, len: number) => stream.slice(from, from + len).reduce((a, b) => (a << 1) | b, 0)
  expect(read(0, 4)).toBe(0b0100)
  const countLen = version <= 9 ? 8 : 16
  const count = read(4, countLen)
  const bytes = Uint8Array.from({ length: count }, (_, i) => read(4 + countLen + i * 8, 8))
  return new TextDecoder().decode(bytes)
}

function readFormat(qr: QrCode): number {
  let bits = 0
  for (let i = 0; i <= 5; i++) bits |= Number(qr.modules[i][8]) << i
  bits |= Number(qr.modules[7][8]) << 6
  bits |= Number(qr.modules[8][8]) << 7
  bits |= Number(qr.modules[8][7]) << 8
  for (let i = 9; i < 15; i++) bits |= Number(qr.modules[8][14 - i]) << i
  return bits
}

describe('QR code encoder', () => {
  it('computes the Reed-Solomon codewords of the standard version 1-M example', () => {
    const data = [32, 91, 11, 120, 209, 114, 220, 77, 67, 64, 236, 17, 236, 17, 236, 17]
    expect(rsRemainder(data, 10)).toEqual([196, 35, 39, 119, 235, 215, 231, 226, 93, 23])
  })

  it('round-trips a short text in a single-block symbol', () => {
    const qr = encodeQr('BeneMS')
    expect(qr.version).toBe(1)
    expect(qr.size).toBe(21)
    expect(decode(qr)).toBe('BeneMS')
  })

  it('round-trips an authenticator setup link that needs several interleaved blocks', () => {
    const url = 'otpauth://totp/BeneMS:grace.wanjiru%40kenyahelp.org?secret=JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP&issuer=BeneMS&algorithm=SHA1&digits=6&period=30'
    const qr = encodeQr(url)
    expect(blockLayout(qr.version).numBlocks).toBeGreaterThan(1)
    expect(qr.size).toBe(qr.version * 4 + 17)
    expect(decode(qr)).toBe(url)
  })

  it('round-trips a version that carries version information blocks', () => {
    const text = 'x'.repeat(200)
    const qr = encodeQr(text)
    expect(qr.version).toBeGreaterThanOrEqual(7)
    expect(decode(qr)).toBe(text)
  })

  it('draws finder patterns, the dark module and a level-M format word matching the chosen mask', () => {
    const qr = encodeQr('otpauth://totp/x?secret=ABC')
    const n = qr.size
    for (const [cx, cy] of [[3, 3], [n - 4, 3], [3, n - 4]]) {
      expect(qr.modules[cy][cx]).toBe(true)
      expect(qr.modules[cy - 2][cx]).toBe(false)
      expect(qr.modules[cy - 3][cx]).toBe(true)
    }
    expect(qr.modules[n - 8][8]).toBe(true)
    const format = readFormat(qr) ^ 0x5412
    expect(format >>> 13).toBe(0)
    expect((format >>> 10) & 7).toBe(qr.mask)
  })

  it('refuses text longer than the largest symbol holds', () => {
    expect(() => encodeQr('x'.repeat(3000))).toThrow(RangeError)
  })
})
