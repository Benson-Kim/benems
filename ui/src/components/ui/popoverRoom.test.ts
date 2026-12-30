import { describe, expect, it } from 'vitest'
import { placeBeside } from './popoverRoom'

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
