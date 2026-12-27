// @vitest-environment node
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { frameCounter } from './core/frameCounter'
import { kidOf, partsOf } from './core/keyRing'
import { ReplayWindow } from './core/replayWindow'
import { decodeHeader } from './core/sframe'
import { callKey, place, storedBoots, TestCaller } from './testing'

const sound = Uint8Array.from({ length: 40 }, (_, at) => at + 1)
const picture = Uint8Array.from({ length: 200 }, (_, at) => (at * 7) % 251)

const callers: TestCaller[] = []
const caller = (...options: ConstructorParameters<typeof TestCaller>) => {
  const made = new TestCaller(...options)
  callers.push(made)
  return made
}
afterEach(() => callers.splice(0).forEach((one) => one.close()))

const headerIn = (frame: Uint8Array | null, clear = 1) => {
  const header = frame && decodeHeader(frame.subarray(clear))
  if (!header) throw new Error('Nothing was sent.')
  return header
}

describe('a call between two people', () => {
  let one: TestCaller
  let two: TestCaller
  beforeEach(async () => {
    one = caller()
    two = caller()
    await one.keys(await callKey())
    await two.keys(await callKey({ own: 1 }))
    await one.begin()
    await two.begin()
  })

  it.each([
    ['sound', 'audio', undefined, sound, 1],
    ['a whole picture', 'video', 'key', picture, 10],
    ['a change of a picture', 'video', 'delta', picture, 3],
  ] as const)('leaves only the start of %s readable, and the other hears it whole', async (_, media, type, data, clear) => {
    const sent = await one.pipe('send', media)(data, type)
    expect(sent?.slice(0, clear)).toEqual(data.slice(0, clear))
    const header = headerIn(sent, clear)
    expect(partsOf(header.kid)).toEqual({ rejoin_seq: 0, leaf_index: 0, epoch: 1 })
    expect(sent).toHaveLength(data.length + header.size + 16)
    expect(String(sent)).not.toContain(String(data.slice(clear, clear + 12)))
    expect(await two.pipe('receive', media, 0)(sent ?? new Uint8Array(), type)).toEqual(data)
  })

  it('drops a frame that was changed, played again, or sent as somebody else', async () => {
    const [first, second] = [await one.pipe('send', 'video')(picture, 'key'), await one.pipe('send', 'video')(picture, 'key')]
    if (!first || !second) throw new Error('Nothing was sent.')
    const heard = two.pipe('receive', 'video', 0)
    const changed = first.slice()
    changed[7] ^= 1
    expect(await heard(changed, 'key')).toBeNull()
    expect(await heard(first, 'key')).toEqual(picture)
    expect(await heard(first, 'key')).toBeNull()
    expect(await two.pipe('receive', 'video', 0)(first, 'key')).toBeNull()
    expect(await two.pipe('receive', 'video', 2)(second, 'key')).toBeNull()
  })

  it('refuses a place that its own list of members does not have', async () => {
    const stranger = caller()
    await stranger.keys(await callKey({ own: 5, members: [place(0), place(1), place(5)] }))
    await stranger.begin()
    const sent = await stranger.pipe('send', 'audio')(sound)
    expect(partsOf(headerIn(sent).kid).leaf_index).toBe(5)
    expect(await two.pipe('receive', 'audio', 5)(sent ?? new Uint8Array())).toBeNull()
  })

  it('sends nothing from the moment someone was taken out until its keys have changed', async () => {
    const say = one.pipe('send', 'audio')
    const before = await say(sound)
    one.worker.hear({ kind: 'require', epoch: 2 })
    expect(one.said.at(-1)).toMatchObject({ kind: 'standing', epoch: 1, is_held: true })
    expect(await say(sound)).toBeNull()

    two.worker.hear({ kind: 'require', epoch: 2 })
    expect(await two.pipe('receive', 'audio', 0)(before ?? new Uint8Array())).toBeNull()

    await one.keys(await callKey({ epoch: 2 }))
    await two.keys(await callKey({ epoch: 2, own: 1 }))
    expect(one.said.at(-1)).toMatchObject({ epoch: 2, is_held: false })
    const after = await say(sound)
    expect(partsOf(headerIn(after).kid).epoch).toBe(2)
    expect(await two.pipe('receive', 'audio', 0)(after ?? new Uint8Array())).toEqual(sound)
  })

  it('lets nothing in or out while the call is silent, and goes on after it', async () => {
    const say = one.pipe('send', 'audio')
    const heard = two.pipe('receive', 'audio', 0)
    const early = await say(sound)
    for (const { worker } of [one, two]) worker.hear({ kind: 'silence', is_silent: true })
    expect(await say(sound)).toBeNull()
    expect(await heard(early ?? new Uint8Array())).toBeNull()
    for (const { worker } of [one, two]) worker.hear({ kind: 'silence', is_silent: false })
    expect(await heard((await say(sound)) ?? new Uint8Array())).toEqual(sound)
  })

  it('says how many devices have the keys', () => {
    expect(one.said.at(-1)).toMatchObject({ kind: 'standing', device_count: 2 })
  })

  it('no longer hears a connection once it heard the one after it', async () => {
    const say = one.pipe('send', 'audio')
    const old = [await say(sound), await say(sound)]
    const heard = two.pipe('receive', 'audio', 0)
    expect(await heard(old[0] ?? new Uint8Array())).toEqual(sound)
    await one.keys(await callKey({ rejoin_seq: 1 }))
    await two.keys(await callKey({ rejoin_seq: 1, own: 1 }))
    await one.begin(1)
    expect(await heard((await say(sound)) ?? new Uint8Array())).toEqual(sound)
    expect(await heard(old[1] ?? new Uint8Array())).toBeNull()
  })
})

it('hears frames under the keys before for five seconds and no longer', async () => {
  let time = 0
  const one = caller()
  const two = caller({ now: () => time })
  await one.keys(await callKey())
  await one.begin()
  await two.keys(await callKey({ own: 1 }), await callKey({ epoch: 2, own: 1 }))
  const say = one.pipe('send', 'audio')
  const heard = two.pipe('receive', 'audio', 0)
  time = 4999
  expect(await heard((await say(sound)) ?? new Uint8Array())).toEqual(sound)
  time = 5000
  expect(await heard((await say(sound)) ?? new Uint8Array())).toBeNull()
})

describe('the count that keeps every frame’s nonce its own', () => {
  it('never comes twice, whether the worker starts again or the device connects again', async () => {
    const nextBoot = storedBoots()
    const used = new Set<string>()
    let frames = 0
    for (const rejoin_seq of [0, 0, 1, 1]) {
      const one = caller({ nextBoot })
      await one.keys(await callKey({ rejoin_seq }))
      await one.begin(rejoin_seq)
      const say = one.pipe('send', 'audio')
      for (let more = 0; more < 5; more += 1) {
        const { kid, ctr } = headerIn(await say(sound))
        used.add(`${kid}:${ctr}`)
        frames += 1
      }
    }
    expect(used.size).toBe(frames)
  })

  it('is shared by everything a person sends', async () => {
    const one = caller()
    await one.keys(await callKey())
    await one.begin()
    const counts = [headerIn(await one.pipe('send', 'audio')(sound)).ctr, headerIn(await one.pipe('send', 'video')(picture, 'delta'), 3).ctr]
    expect(counts[1] - counts[0]).toBe(1n)
  })

  it('stops when it is used up, and goes on after a new start', async () => {
    const counter = await frameCounter(storedBoots(), 2)
    expect([counter.next(), counter.next(), counter.next()]).toEqual([1n << 32n, (1n << 32n) | 1n, null])
    await new Promise((resolve) => setTimeout(resolve))
    expect(counter.next()).toBe(2n << 32n)
  })

  it('is not begun when no number can be stored', async () => {
    const one = caller({ nextBoot: () => Promise.reject(new Error('Full.')) })
    await one.keys(await callKey())
    one.worker.hear({ kind: 'begin', rejoin_seq: 0 })
    expect(await one.pipe('send', 'audio')(sound)).toBeNull()
    expect(one.said).toContainEqual({ kind: 'failed' })
  })
})

it('names a connection, a place and an epoch in one number', () => {
  const kid = kidOf({ rejoin_seq: 3, leaf_index: 0x0102, epoch: 0x1ff })
  expect(kid).toBe(0x030102ffn)
  expect(partsOf(kid)).toEqual({ rejoin_seq: 3, leaf_index: 0x0102, epoch: 0xff })
  expect(() => kidOf({ rejoin_seq: 0, leaf_index: 0x10000, epoch: 0 })).toThrow(RangeError)
})

it('takes late frames once and very late ones never', () => {
  const window = new ReplayWindow()
  expect(window.take(10_000n)).toBe(true)
  expect(window.take(9_000n)).toBe(true)
  expect(window.take(9_000n)).toBe(false)
  expect(window.take(5_000n)).toBe(false)
  for (let ctr = 10_001n; ctr < 20_000n; ctr += 1n) window.take(ctr)
  expect(window.isNew(19_000n)).toBe(false)
  expect(window.isNew(20_000n)).toBe(true)
})
