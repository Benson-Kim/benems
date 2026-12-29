import { describe, expect, it } from 'vitest'
import { computePillBox, computeRows, computeScrollTarget, initialPillBox } from './useSlidingPill'

describe('computePillBox', () => {
  it('computes local x and width accounting for clientLeft and scrollLeft', () => {
    const box = computePillBox(
      { left: 100, width: 300 },
      { left: 180, width: 64 },
      { offsetWidth: 300, clientLeft: 1, scrollLeft: 40 },
    )
    expect(box).toEqual({ width: 64, x: 119, opacity: 1 })
  })

  it('compensates for CSS scale() transforms on enclosing Modal/Popover containers', () => {
    // 200px container scaled by 0.96 -> 192px rect; 50px item at local x=60 -> 48px rect at delta=57.6
    const box = computePillBox(
      { left: 100, width: 192 },
      { left: 157.6, width: 48 },
      { offsetWidth: 200, clientLeft: 0, scrollLeft: 0 },
    )
    expect(box.opacity).toBe(1)
    expect(box.width).toBeCloseTo(50, 5)
    expect(box.x).toBeCloseTo(60, 5)
  })

  it('ignores sub-pixel integer rounding differences between rect.width and offsetWidth', () => {
    const box = computePillBox(
      { left: 10, width: 62.4 },
      { left: 41.2, width: 31.2 },
      { offsetWidth: 62, clientLeft: 0, scrollLeft: 0 },
    )
    expect(box.width).toBeCloseTo(31.2, 5)
    expect(box.x).toBeCloseTo(31.2, 5)
  })

  it('returns initialPillBox when hidden (0 width) or when scale underflows to Infinity', () => {
    expect(
      computePillBox(
        { left: 0, width: 0 },
        { left: 0, width: 40 },
        { offsetWidth: 0, clientLeft: 0, scrollLeft: 0 },
      ),
    ).toEqual(initialPillBox)

    expect(
      computePillBox(
        { left: 0, width: 1e-308 },
        { left: 0, width: 40 },
        { offsetWidth: 100, clientLeft: 0, scrollLeft: 0 },
      ),
    ).toEqual(initialPillBox)
  })
})

describe('computeRows', () => {
  it('measures from the top inside the border, also while the container is scaled', () => {
    const rect = (top: number, height: number) => ({ top, height }) as DOMRectReadOnly
    expect(computeRows(rect(200, 80), rect(241, 36), { offsetHeight: 80, clientTop: 1, scrollTop: 0 })).toEqual({ height: 36, y: 40 })
    const small = computeRows(rect(200, 40), rect(220.5, 18), { offsetHeight: 80, clientTop: 1, scrollTop: 0 })
    expect(small.height).toBeCloseTo(36, 5)
    expect(small.y).toBeCloseTo(40, 5)
  })
})

describe('computeScrollTarget', () => {
  it('returns null when container does not overflow or item is already fully visible', () => {
    expect(
      computeScrollTarget(
        { left: 0, width: 300 },
        { left: 100, width: 80 },
        { offsetWidth: 300, clientLeft: 0, clientWidth: 300, scrollLeft: 0, scrollWidth: 300 },
      ),
    ).toBeNull()

    expect(
      computeScrollTarget(
        { left: 0, width: 300 },
        { left: 50, width: 80 },
        { offsetWidth: 300, clientLeft: 0, clientWidth: 300, scrollLeft: 0, scrollWidth: 600 },
      ),
    ).toBeNull()
  })

  it('scrolls horizontally to reveal clipped items in LTR with clamping', () => {
    // Clipped off the right edge: itemRight = 410 > 300 -> 410 - 300 + 8 = 118
    expect(
      computeScrollTarget(
        { left: 0, width: 300 },
        { left: 320, width: 90 },
        { offsetWidth: 300, clientLeft: 0, clientWidth: 300, scrollLeft: 0, scrollWidth: 600 },
      ),
    ).toBe(118)

    // Clipped off the left edge: scrollLeft = 120, item at viewport -100 -> itemLeft = 20 -> 20 - 8 = 12
    expect(
      computeScrollTarget(
        { left: 0, width: 300 },
        { left: -100, width: 80 },
        { offsetWidth: 300, clientLeft: 0, clientWidth: 300, scrollLeft: 120, scrollWidth: 600 },
      ),
    ).toBe(12)
  })

  it('clamps negative scrollLeft range [-maxScroll, 0] in RTL containers', () => {
    // RTL container: scrollLeft in [-300, 0], currently at 0; item clipped off the left edge at -120
    expect(
      computeScrollTarget(
        { left: 0, width: 300 },
        { left: -120, width: 80 },
        { offsetWidth: 300, clientLeft: 0, clientWidth: 300, scrollLeft: 0, scrollWidth: 600 },
        true,
      ),
    ).toBe(-128)
  })
})
