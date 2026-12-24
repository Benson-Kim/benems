/**
 * QR code encoder (ISO/IEC 18004), byte mode at error-correction level M. Built in so an
 * authenticator setup secret is drawn on this page and never sent to a third-party image service.
 */

const ECC_PER_BLOCK_M = [-1, 10, 16, 26, 18, 24, 16, 18, 22, 22, 26, 30, 22, 22, 24, 24, 28, 28, 26, 26, 26, 26, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28]
const BLOCKS_M = [-1, 1, 1, 1, 2, 2, 4, 4, 4, 5, 5, 5, 8, 9, 9, 10, 10, 11, 13, 14, 16, 17, 17, 18, 20, 21, 23, 25, 26, 28, 29, 31, 33, 35, 37, 38, 40, 43, 45, 47, 49]
/** Format-information value for level M. */
const FORMAT_BITS_M = 0

export interface QrBlockLayout {
  numBlocks: number
  eccPerBlock: number
  rawCodewords: number
}

export interface QrCode {
  version: number
  size: number
  mask: number
  /** `modules[y][x]` is true for a dark module. */
  modules: boolean[][]
  isFunction: boolean[][]
}

const bit = (value: number, i: number) => ((value >>> i) & 1) !== 0

function rawDataModules(version: number): number {
  let result = (16 * version + 128) * version + 64
  if (version >= 2) {
    const align = Math.floor(version / 7) + 2
    result -= (25 * align - 10) * align - 55
    if (version >= 7) result -= 36
  }
  return result
}

export function blockLayout(version: number): QrBlockLayout {
  return { numBlocks: BLOCKS_M[version], eccPerBlock: ECC_PER_BLOCK_M[version], rawCodewords: Math.floor(rawDataModules(version) / 8) }
}

const dataCodewords = (version: number) => {
  const { numBlocks, eccPerBlock, rawCodewords } = blockLayout(version)
  return rawCodewords - eccPerBlock * numBlocks
}

const countBits = (version: number) => (version <= 9 ? 8 : 16)

function gfMultiply(x: number, y: number): number {
  let z = 0
  for (let i = 7; i >= 0; i--) {
    z = (z << 1) ^ ((z >>> 7) * 0x11d)
    z ^= ((y >>> i) & 1) * x
  }
  return z
}

function rsDivisor(degree: number): number[] {
  const result = new Array<number>(degree).fill(0)
  result[degree - 1] = 1
  let root = 1
  for (let i = 0; i < degree; i++) {
    for (let j = 0; j < degree; j++) {
      result[j] = gfMultiply(result[j], root)
      if (j + 1 < degree) result[j] ^= result[j + 1]
    }
    root = gfMultiply(root, 0x02)
  }
  return result
}

export function rsRemainder(data: readonly number[], degree: number): number[] {
  const divisor = rsDivisor(degree)
  const result = new Array<number>(degree).fill(0)
  for (const b of data) {
    const factor = b ^ (result.shift() as number)
    result.push(0)
    divisor.forEach((coef, i) => (result[i] ^= gfMultiply(coef, factor)))
  }
  return result
}

function interleaveWithEcc(data: readonly number[], version: number): number[] {
  const { numBlocks, eccPerBlock, rawCodewords } = blockLayout(version)
  const numShort = numBlocks - (rawCodewords % numBlocks)
  const shortLen = Math.floor(rawCodewords / numBlocks)
  const blocks: number[][] = []
  for (let i = 0, k = 0; i < numBlocks; i++) {
    const part = data.slice(k, k + shortLen - eccPerBlock + (i < numShort ? 0 : 1))
    k += part.length
    const ecc = rsRemainder(part, eccPerBlock)
    if (i < numShort) part.push(0)
    blocks.push(part.concat(ecc))
  }
  const result: number[] = []
  for (let i = 0; i < blocks[0].length; i++) {
    blocks.forEach((block, j) => {
      if (i !== shortLen - eccPerBlock || j >= numShort) result.push(block[i])
    })
  }
  return result
}

/** Row and column centres of the alignment patterns; exported for tests. */
export function alignmentPositions(version: number): number[] {
  if (version === 1) return []
  const count = Math.floor(version / 7) + 2
  const step = Math.floor((version * 8 + count * 3 + 5) / (count * 4 - 4)) * 2
  const result = [6]
  for (let pos = version * 4 + 10; result.length < count; pos -= step) result.splice(1, 0, pos)
  return result
}

export function maskApplies(mask: number, x: number, y: number): boolean {
  switch (mask) {
    case 0: return (x + y) % 2 === 0
    case 1: return y % 2 === 0
    case 2: return x % 3 === 0
    case 3: return (x + y) % 3 === 0
    case 4: return (Math.floor(x / 3) + Math.floor(y / 2)) % 2 === 0
    case 5: return ((x * y) % 2) + ((x * y) % 3) === 0
    case 6: return (((x * y) % 2) + ((x * y) % 3)) % 2 === 0
    default: return (((x + y) % 2) + ((x * y) % 3)) % 2 === 0
  }
}

class Grid {
  readonly modules: boolean[][]
  readonly isFunction: boolean[][]
  readonly version: number
  readonly size: number

  constructor(version: number, size: number) {
    this.version = version
    this.size = size
    this.modules = Array.from({ length: size }, () => new Array<boolean>(size).fill(false))
    this.isFunction = Array.from({ length: size }, () => new Array<boolean>(size).fill(false))
  }

  setFunction(x: number, y: number, dark: boolean) {
    this.modules[y][x] = dark
    this.isFunction[y][x] = true
  }

  drawFunctionPatterns() {
    for (let i = 0; i < this.size; i++) {
      this.setFunction(6, i, i % 2 === 0)
      this.setFunction(i, 6, i % 2 === 0)
    }
    this.drawFinder(3, 3)
    this.drawFinder(this.size - 4, 3)
    this.drawFinder(3, this.size - 4)
    const positions = alignmentPositions(this.version)
    const last = positions.length - 1
    positions.forEach((px, i) =>
      positions.forEach((py, j) => {
        const corner = (i === 0 && j === 0) || (i === 0 && j === last) || (i === last && j === 0)
        if (!corner) this.drawAlignment(px, py)
      }),
    )
    this.drawFormat(0)
    this.drawVersion()
  }

  drawFinder(cx: number, cy: number) {
    for (let dy = -4; dy <= 4; dy++) {
      for (let dx = -4; dx <= 4; dx++) {
        const dist = Math.max(Math.abs(dx), Math.abs(dy))
        const x = cx + dx
        const y = cy + dy
        if (x >= 0 && x < this.size && y >= 0 && y < this.size) this.setFunction(x, y, dist !== 2 && dist !== 4)
      }
    }
  }

  drawAlignment(cx: number, cy: number) {
    for (let dy = -2; dy <= 2; dy++) {
      for (let dx = -2; dx <= 2; dx++) this.setFunction(cx + dx, cy + dy, Math.max(Math.abs(dx), Math.abs(dy)) !== 1)
    }
  }

  drawFormat(mask: number) {
    const data = (FORMAT_BITS_M << 3) | mask
    let rem = data
    for (let i = 0; i < 10; i++) rem = (rem << 1) ^ ((rem >>> 9) * 0x537)
    const bits = ((data << 10) | rem) ^ 0x5412
    for (let i = 0; i <= 5; i++) this.setFunction(8, i, bit(bits, i))
    this.setFunction(8, 7, bit(bits, 6))
    this.setFunction(8, 8, bit(bits, 7))
    this.setFunction(7, 8, bit(bits, 8))
    for (let i = 9; i < 15; i++) this.setFunction(14 - i, 8, bit(bits, i))
    for (let i = 0; i < 8; i++) this.setFunction(this.size - 1 - i, 8, bit(bits, i))
    for (let i = 8; i < 15; i++) this.setFunction(8, this.size - 15 + i, bit(bits, i))
    this.setFunction(8, this.size - 8, true)
  }

  drawVersion() {
    if (this.version < 7) return
    let rem = this.version
    for (let i = 0; i < 12; i++) rem = (rem << 1) ^ ((rem >>> 11) * 0x1f25)
    const bits = (this.version << 12) | rem
    for (let i = 0; i < 18; i++) {
      const a = this.size - 11 + (i % 3)
      const b = Math.floor(i / 3)
      this.setFunction(a, b, bit(bits, i))
      this.setFunction(b, a, bit(bits, i))
    }
  }

  drawCodewords(data: readonly number[]) {
    let i = 0
    for (let right = this.size - 1; right >= 1; right -= 2) {
      if (right === 6) right = 5
      for (let vert = 0; vert < this.size; vert++) {
        for (let j = 0; j < 2; j++) {
          const x = right - j
          const upward = ((right + 1) & 2) === 0
          const y = upward ? this.size - 1 - vert : vert
          if (!this.isFunction[y][x] && i < data.length * 8) {
            this.modules[y][x] = bit(data[i >>> 3], 7 - (i & 7))
            i++
          }
        }
      }
    }
  }

  applyMask(mask: number) {
    for (let y = 0; y < this.size; y++) {
      for (let x = 0; x < this.size; x++) {
        if (!this.isFunction[y][x] && maskApplies(mask, x, y)) this.modules[y][x] = !this.modules[y][x]
      }
    }
  }

  penalty(): number {
    const n = this.size
    const m = this.modules
    let score = 0
    const line = (get: (i: number) => boolean) => {
      let run = 1
      for (let i = 1; i <= n; i++) {
        if (i < n && get(i) === get(i - 1)) run++
        else {
          if (run >= 5) score += 3 + (run - 5)
          run = 1
        }
      }
      const finderLike = [true, false, true, true, true, false, true]
      for (let i = 0; i + 7 <= n; i++) {
        if (!finderLike.every((v, k) => get(i + k) === v)) continue
        const lightBefore = [1, 2, 3, 4].every((k) => i - k < 0 || !get(i - k))
        const lightAfter = [0, 1, 2, 3].every((k) => i + 7 + k >= n || !get(i + 7 + k))
        if (lightBefore || lightAfter) score += 40
      }
    }
    for (let y = 0; y < n; y++) line((x) => m[y][x])
    for (let x = 0; x < n; x++) line((y) => m[y][x])
    let dark = 0
    for (let y = 0; y < n; y++) {
      for (let x = 0; x < n; x++) {
        if (m[y][x]) dark++
        if (x + 1 < n && y + 1 < n && m[y][x] === m[y][x + 1] && m[y][x] === m[y + 1][x] && m[y][x] === m[y + 1][x + 1]) score += 3
      }
    }
    const total = n * n
    score += (Math.ceil(Math.abs(dark * 20 - total * 10) / total) - 1) * 10
    return score
  }
}

function dataCodewordsFor(bytes: Uint8Array, version: number): number[] {
  const capacity = dataCodewords(version) * 8
  const bits: number[] = []
  const push = (value: number, length: number) => {
    for (let i = length - 1; i >= 0; i--) bits.push((value >>> i) & 1)
  }
  push(0b0100, 4)
  push(bytes.length, countBits(version))
  bytes.forEach((b) => push(b, 8))
  push(0, Math.min(4, capacity - bits.length))
  push(0, (8 - (bits.length % 8)) % 8)
  const result: number[] = []
  for (let i = 0; i < bits.length; i += 8) result.push(bits.slice(i, i + 8).reduce((acc, b) => (acc << 1) | b, 0))
  for (let pad = 0xec; result.length < capacity / 8; pad ^= 0xec ^ 0x11) result.push(pad)
  return result
}

export function encodeQr(text: string): QrCode {
  const bytes = new TextEncoder().encode(text)
  let version = 1
  while (version <= 40 && 4 + countBits(version) + bytes.length * 8 > dataCodewords(version) * 8) version++
  if (version > 40) throw new RangeError('Text is too long for a QR code.')
  const size = version * 4 + 17
  const codewords = interleaveWithEcc(dataCodewordsFor(bytes, version), version)

  let best: { mask: number; score: number } | null = null
  for (let mask = 0; mask < 8; mask++) {
    const trial = new Grid(version, size)
    trial.drawFunctionPatterns()
    trial.drawCodewords(codewords)
    trial.applyMask(mask)
    trial.drawFormat(mask)
    const score = trial.penalty()
    if (best === null || score < best.score) best = { mask, score }
  }
  const mask = (best as { mask: number }).mask
  const grid = new Grid(version, size)
  grid.drawFunctionPatterns()
  grid.drawCodewords(codewords)
  grid.applyMask(mask)
  grid.drawFormat(mask)
  return { version, size, mask, modules: grid.modules, isFunction: grid.isFunction }
}
