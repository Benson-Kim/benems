import { describe, expect, it } from 'vitest'
import { DeliberatePress } from './useDeliberatePress'

const accepted = (...times: number[]) => {
  const press = new DeliberatePress('next')
  press.means('send', 1000)
  return times.map((at) => press.accepts(at))
}

describe('a button that has just come to mean something else', () => {
  it('leaves out the second half of a double press, also when a slow phone gets to it late', () => {
    expect(accepted(1200)).toEqual([false])
    expect(accepted(990)).toEqual([false])
  })

  it('lets somebody on who keeps pressing, after a second and a half', () => {
    expect(accepted(1500, 2000, 2500)).toEqual([false, false, true])
  })

  it('leaves out a whole run of presses on what cannot be undone, and takes the first one after a rest', () => {
    const press = new DeliberatePress('next')
    press.means('send', 1000)
    expect([1300, 1700, 2100, 2500, 3000, 3700].map((at) => press.accepts(at, { isFinal: true }))).toEqual([false, false, false, false, false, true])
  })

  it('takes a press that comes after a moment', () => {
    expect(accepted(1700, 1750)).toEqual([true, true])
  })

  it('takes a press at once while it means what it always did', () => {
    const press = new DeliberatePress('next')
    press.means('next', 1000)
    expect(press.accepts(1010)).toBe(true)
  })
})
