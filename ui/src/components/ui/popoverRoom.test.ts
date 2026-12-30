import { afterEach, describe, expect, it, vi } from 'vitest'
import { nudge, placeBeside, visibleEdges } from './popoverRoom'

const window = { top: 0, bottom: 800 }
const field = (top: number) => ({ top, bottom: top + 36 })

describe('where a list opens', () => {
  it('opens below while it fits there', () => {
    expect(placeBeside(field(300), window, 280)).toEqual({ flipUp: false, room: 450 })
  })

  it('opens above when only that side has the room', () => {
    expect(placeBeside(field(600), window, 280)).toEqual({ flipUp: true, room: 586 })
  })

  it('keeps to the larger side of a low area when it fits on neither', () => {
    const lowForm = { top: 100, bottom: 480 }
    expect(placeBeside(field(200), lowForm, 280)).toEqual({ flipUp: false, room: 230 })
    expect(placeBeside(field(320), lowForm, 280)).toEqual({ flipUp: true, room: 206 })
  })

  it('opens below, where it can be scrolled to, when there is hardly any room above either', () => {
    expect(placeBeside(field(200), { top: 100, bottom: 240 }, 280)).toEqual({ flipUp: false, room: 144 })
    expect(placeBeside(field(200), { top: 100, bottom: 240 }, 80)).toEqual({ flipUp: true, room: 144 })
  })

  it('never shrinks to a sliver', () => {
    expect(placeBeside(field(150), { top: 100, bottom: 250 }, 280)).toEqual({ flipUp: false, room: 144 })
  })
})

describe('what can be seen around a field', () => {
  const body = { parentElement: null }
  const box = (top: number, bottom: number, overflowY: string, parentElement: object = body) => ({ parentElement, overflowY, getBoundingClientRect: () => ({ top, bottom, left: 200, right: 900 }) })
  const seenIn = (parentElement: object) => visibleEdges({ parentElement } as unknown as Element)

  const page = () => {
    vi.stubGlobal('window', { innerHeight: 800, innerWidth: 1200 })
    vi.stubGlobal('document', { body })
    vi.stubGlobal('getComputedStyle', ({ overflowY }: { overflowY: string }) => ({ overflowY }))
  }
  afterEach(() => vi.unstubAllGlobals())

  it('is the window when nothing around it scrolls', () => {
    page()
    expect(seenIn(box(100, 300, 'visible'))).toEqual({ top: 0, bottom: 800, left: 0, right: 1200 })
  })

  it('ends where the scrolling part of a form ends, not at the window', () => {
    page()
    expect(seenIn(box(-500, 900, 'visible', box(110, 460, 'auto')))).toEqual({ top: 110, bottom: 460, left: 200, right: 900 })
  })

  it('is what all scrolling areas around it leave, and never more than the window', () => {
    page()
    expect(seenIn(box(-40, 700, 'auto', box(60, 900, 'hidden')))).toEqual({ top: 60, bottom: 700, left: 200, right: 900 })
  })
})

describe('sideways', () => {
  const edges = { left: 100, right: 500 }

  it.each([
    ['inside', { left: 150, right: 400 }, 0],
    ['past the right edge', { left: 300, right: 520 }, -28],
    ['past the left edge', { left: 90, right: 300 }, 18],
    ['wider than what can be seen', { left: 120, right: 700 }, -12],
  ])('a panel %s', (_, panel, by) => {
    expect(nudge(panel, edges)).toBe(by)
  })
})
