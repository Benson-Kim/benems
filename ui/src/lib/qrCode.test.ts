import { describe, expect, it } from 'vitest'
import { alignmentPositions, blockLayout, encodeQr, maskApplies, rsRemainder, type QrCode } from './qrCode'

/** Unmasks the data area and reads its codewords in the zigzag order, skipping the given function modules. */
function readCodewords(qr: QrCode, isFunction: (x: number, y: number) => boolean, mask: number): number[] {
  const { size, modules } = qr
  const bits: number[] = []
  for (let right = size - 1; right >= 1; right -= 2) {
    if (right === 6) right = 5
    for (let vert = 0; vert < size; vert++) {
      for (let j = 0; j < 2; j++) {
        const x = right - j
        const y = ((right + 1) & 2) === 0 ? size - 1 - vert : vert
        if (!isFunction(x, y)) bits.push((modules[y][x] !== maskApplies(mask, x, y)) ? 1 : 0)
      }
    }
  }
  const codewords: number[] = []
  for (let i = 0; i + 8 <= bits.length; i += 8) codewords.push(bits.slice(i, i + 8).reduce((a, b) => (a << 1) | b, 0))
  return codewords
}

/** Reads a QR symbol back to its text: unmask, zigzag read, de-interleave, check each block's ECC, parse byte mode. */
function decode(qr: QrCode): string {
  const { version } = qr
  const { numBlocks, eccPerBlock, rawCodewords } = blockLayout(version)
  const codewords = readCodewords(qr, (x, y) => qr.isFunction[y][x], qr.mask).slice(0, rawCodewords)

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

  it('places the alignment patterns at the centres listed in the QR specification', () => {
    expect(alignmentPositions(1)).toEqual([])
    expect(alignmentPositions(2)).toEqual([6, 18])
    expect(alignmentPositions(7)).toEqual([6, 22, 38])
    expect(alignmentPositions(15)).toEqual([6, 26, 48, 70])
    expect(alignmentPositions(22)).toEqual([6, 26, 50, 74, 98])
    expect(alignmentPositions(32)).toEqual([6, 34, 60, 86, 112, 138])
    expect(alignmentPositions(36)).toEqual([6, 24, 50, 76, 102, 128, 154])
    expect(alignmentPositions(40)).toEqual([6, 30, 58, 86, 114, 142, 170])
  })

  it('writes the version information words listed in the QR specification', () => {
    // Version 7 holds 122 bytes at level M and version 8 holds 152, so these lengths pick each one
    for (const [length, version, word] of [[110, 7, 0x07c94], [130, 8, 0x085bc]]) {
      const qr = encodeQr('x'.repeat(length))
      expect(qr.version).toBe(version)
      let topRight = 0
      let bottomLeft = 0
      for (let i = 0; i < 18; i++) {
        const a = qr.size - 11 + (i % 3)
        const b = Math.floor(i / 3)
        topRight |= Number(qr.modules[b][a]) << i
        bottomLeft |= Number(qr.modules[a][b]) << i
      }
      expect(topRight).toBe(word)
      expect(bottomLeft).toBe(word)
    }
  })

  it('draws an alignment pattern at every non-finder centre of a version 7 symbol', () => {
    const qr = encodeQr('x'.repeat(110))
    for (const cy of [6, 22, 38]) {
      for (const cx of [6, 22, 38]) {
        if ((cx === 6 && cy === 6) || (cx === 6 && cy === 38) || (cx === 38 && cy === 6)) continue
        for (let dy = -2; dy <= 2; dy++) {
          for (let dx = -2; dx <= 2; dx++) expect(qr.modules[cy + dy][cx + dx]).toBe(Math.max(Math.abs(dx), Math.abs(dy)) !== 1)
        }
      }
    }
  })

  it('encodes "BeneMS" into the hand-derived version 1-M codewords', () => {
    const qr = encodeQr('BeneMS')
    // Version 1 function modules from the specification: finders with separators and format areas, and the timing lines
    const isFunction = (x: number, y: number) => (x <= 8 && y <= 8) || (x >= 13 && y <= 8) || (x <= 8 && y >= 13) || x === 6 || y === 6
    for (let y = 0; y < 21; y++) for (let x = 0; x < 21; x++) expect(qr.isFunction[y][x]).toBe(isFunction(x, y))

    const mask = ((readFormat(qr) ^ 0x5412) >>> 10) & 7
    // Byte mode 0100, count 6, the six bytes, terminator 0000, then the pad bytes 0xEC and 0x11 to 16 codewords
    const data = [0x40, 0x64, 0x26, 0x56, 0xe6, 0x54, 0xd5, 0x30, 0xec, 0x11, 0xec, 0x11, 0xec, 0x11, 0xec, 0x11]
    expect(readCodewords(qr, isFunction, mask)).toEqual([...data, ...rsRemainder(data, 10)])
  })

  it('refuses text longer than the largest symbol holds', () => {
    expect(() => encodeQr('x'.repeat(3000))).toThrow(RangeError)
  })
})
