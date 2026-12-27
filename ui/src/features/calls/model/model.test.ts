import { describe, expect, it } from 'vitest'
import { lossMeter, soundOnlyRule } from './network'
import { readRejoinSeq, readRoomState } from './roomState'
import { safetyCode } from './words'

describe('sound only', () => {
  const after = (samples: [seconds: number, loss: number][]) => {
    const rule = soundOnlyRule()
    return samples.map(([seconds, loss]) => rule(loss, seconds * 1000))
  }

  it('begins after four bad seconds in a row', () => {
    expect(after([[0, 0.09], [3, 0.2], [4, 0.09]])).toEqual([false, false, true])
    expect(after([[0, 0.09], [3, 0.08], [4, 0.09], [7, 0.09], [8, 0.09]])).toEqual([false, false, false, false, true])
  })

  it('ends after fifteen good seconds in a row', () => {
    const down: [number, number][] = [[0, 0.5], [4, 0.5]]
    expect(after([...down, [5, 0], [19, 0], [20, 0.08]]).slice(2)).toEqual([true, true, false])
    expect(after([...down, [5, 0], [19, 0.09], [20, 0], [34, 0], [35, 0]]).slice(2)).toEqual([true, true, true, true, false])
  })
})

it('measures loss since the last look, in the worse direction', () => {
  const measure = lossMeter()
  const heard = (packetsLost: number, packetsReceived: number) => [{ id: 'in', type: 'inbound-rtp', packetsLost, packetsReceived }]
  expect(measure([heard(50, 50)])).toBe(0)
  expect(measure([heard(60, 140)])).toBeCloseTo(0.1)
  expect(measure([heard(60, 240), [{ id: 'out', type: 'remote-inbound-rtp', fractionLost: 0.3 }]])).toBe(0.3)
  expect(measure([])).toBe(0)
})

it('reads only what the server would write', () => {
  expect(readRoomState('{"version":4,"state":"safeguarding_paused","required_min_mls_epoch":7,"stage_mode":false}')).toEqual({ version: 4, isPaused: true, requiredEpoch: 7 })
  for (const text of [undefined, '', 'x', '{}', 'null', '{"version":"4","state":"live","required_min_mls_epoch":7}']) expect(readRoomState(text)).toBeNull()
  expect(readRejoinSeq('{"rejoin_seq":2,"leaf_index":0}')).toBe(2)
  for (const text of [undefined, '{"rejoin_seq":-1}', '{"rejoin_seq":"2"}', '[']) expect(readRejoinSeq(text)).toBeNull()
})

it('writes six bytes as three groups of five digits, a different one for each value', () => {
  expect(safetyCode(Uint8Array.of(0, 0, 0, 1, 255, 255))).toEqual(['00000', '00001', '65535'])
})
