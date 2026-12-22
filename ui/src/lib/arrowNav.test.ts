import type { KeyboardEvent } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { arrowNav } from './arrowNav'

type FakeButton = {
  id: string
  focus: ReturnType<typeof vi.fn>
  click: ReturnType<typeof vi.fn>
  closest: () => null
}

function makeButton(id: string): FakeButton {
  return {
    id,
    focus: vi.fn(),
    click: vi.fn(),
    closest: () => null,
  }
}

function makeEvent(
  role: string | null,
  buttons: FakeButton[],
  active: FakeButton,
  overrides: Partial<KeyboardEvent<HTMLElement>>,
) {
  ;(globalThis as unknown as { document?: { activeElement: unknown } }).document = { activeElement: active }
  const preventDefault = vi.fn()
  const querySelectorAll = vi.fn(() => buttons)
  const event = {
    key: 'ArrowRight',
    defaultPrevented: false,
    nativeEvent: { isComposing: false },
    altKey: false,
    ctrlKey: false,
    metaKey: false,
    preventDefault,
    currentTarget: {
      getAttribute: (name: string) => (name === 'role' ? role : null),
      querySelectorAll,
    },
    ...overrides,
  } as unknown as KeyboardEvent<HTMLElement>
  return { event, preventDefault, querySelectorAll }
}

afterEach(() => {
  delete (globalThis as unknown as { document?: unknown }).document
  delete (globalThis as unknown as { getComputedStyle?: unknown }).getComputedStyle
})

describe('arrowNav', () => {
  it('ignores modified keystrokes so browser shortcuts like Alt/Cmd+Arrow work', () => {
    const [a, b] = [makeButton('a'), makeButton('b')]
    for (const mod of [{ altKey: true }, { ctrlKey: true }, { metaKey: true }]) {
      const { event, preventDefault } = makeEvent('tablist', [a, b], a, { key: 'ArrowLeft', ...mod })
      arrowNav(event, true)
      expect(preventDefault).not.toHaveBeenCalled()
      expect(b.focus).not.toHaveBeenCalled()
      expect(b.click).not.toHaveBeenCalled()
    }
  })

  it('respects already-handled defaultPrevented events, IME composition, and excludes aria-disabled buttons', () => {
    const [a, b] = [makeButton('a'), makeButton('b')]
    const handled = makeEvent('tablist', [a, b], a, { key: 'ArrowRight', defaultPrevented: true })
    arrowNav(handled.event, true)
    expect(handled.preventDefault).not.toHaveBeenCalled()
    expect(b.focus).not.toHaveBeenCalled()

    const composing = makeEvent('tablist', [a, b], a, {
      key: 'ArrowRight',
      nativeEvent: { isComposing: true } as unknown as KeyboardEvent['nativeEvent'],
    })
    arrowNav(composing.event, true)
    expect(composing.preventDefault).not.toHaveBeenCalled()
    expect(b.focus).not.toHaveBeenCalled()

    const normal = makeEvent('tablist', [a, b], a, { key: 'ArrowRight' })
    arrowNav(normal.event, false)
    expect(normal.querySelectorAll).toHaveBeenCalledWith('button:not(:disabled):not([aria-disabled="true"])')
  })

  it('supports ArrowDown and ArrowUp on radiogroup containers per WAI-ARIA APG', () => {
    const [a, b, c] = [makeButton('a'), makeButton('b'), makeButton('c')]
    const down = makeEvent('radiogroup', [a, b, c], a, { key: 'ArrowDown' })
    arrowNav(down.event, true)
    expect(down.preventDefault).toHaveBeenCalledTimes(1)
    expect(b.focus).toHaveBeenCalledTimes(1)
    expect(b.click).toHaveBeenCalledTimes(1)

    const up = makeEvent('radiogroup', [a, b, c], a, { key: 'ArrowUp' })
    arrowNav(up.event, true)
    expect(up.preventDefault).toHaveBeenCalledTimes(1)
    expect(c.focus).toHaveBeenCalledTimes(1)
    expect(c.click).toHaveBeenCalledTimes(1)
  })

  it('flips ArrowLeft and ArrowRight in RTL containers', () => {
    ;(globalThis as unknown as { getComputedStyle?: () => { direction: string } }).getComputedStyle = () => ({
      direction: 'rtl',
    })
    const [a, b, c] = [makeButton('a'), makeButton('b'), makeButton('c')]
    const left = makeEvent('tablist', [a, b, c], a, { key: 'ArrowLeft' })
    arrowNav(left.event, true)
    expect(b.focus).toHaveBeenCalledTimes(1)
    expect(b.click).toHaveBeenCalledTimes(1)

    const right = makeEvent('tablist', [a, b, c], a, { key: 'ArrowRight' })
    arrowNav(right.event, true)
    expect(c.focus).toHaveBeenCalledTimes(1)
    expect(c.click).toHaveBeenCalledTimes(1)
  })

  it('does not hijack ArrowUp/ArrowDown on horizontal tablists', () => {
    const [a, b] = [makeButton('a'), makeButton('b')]
    const down = makeEvent('tablist', [a, b], a, { key: 'ArrowDown' })
    arrowNav(down.event, true)
    expect(down.preventDefault).not.toHaveBeenCalled()
    expect(b.focus).not.toHaveBeenCalled()
  })

  it('supports Home, End, and wrapping ArrowLeft/ArrowRight', () => {
    const [a, b, c] = [makeButton('a'), makeButton('b'), makeButton('c')]
    const end = makeEvent('tablist', [a, b, c], a, { key: 'End' })
    arrowNav(end.event, false)
    expect(c.focus).toHaveBeenCalledTimes(1)
    expect(c.click).not.toHaveBeenCalled()

    const wrap = makeEvent('tablist', [a, b, c], c, { key: 'ArrowRight' })
    arrowNav(wrap.event, true)
    expect(a.focus).toHaveBeenCalledTimes(1)
    expect(a.click).toHaveBeenCalledTimes(1)
  })
})
