import { describe, expect, it, vi } from 'vitest'
import type { KeyboardEvent as ReactKeyboardEvent } from 'react'
import { dialogKeyAction, type FocusPlace, type KeyPress } from './dialogKeys'
import { keepKeysInDialog } from './useDialog'

const press = (key: string, over: Partial<KeyPress> = {}): KeyPress => ({ key, shiftKey: false, repeat: false, defaultPrevented: false, ...over })
const on = (at: number, over: Partial<FocusPlace> = {}): FocusPlace => ({ items: 3, at, inside: true, ...over })
const outside: FocusPlace = { items: 3, at: -1, inside: false }

describe('keys in the dialog on top', () => {
  it('closes on Escape, wherever focus is', () => {
    expect(dialogKeyAction(press('Escape'), on(1))).toBe('close')
    expect(dialogKeyAction(press('Escape'), outside)).toBe('close')
  })

  it('closes one dialog for each press, however long Escape is held', () => {
    expect(dialogKeyAction(press('Escape', { repeat: true }), on(1))).toBeNull()
  })

  it('keeps going round while Tab is held', () => {
    expect(dialogKeyAction(press('Tab', { repeat: true }), on(2))).toBe('first')
  })

  it('leaves a key that an open list or calendar already used', () => {
    expect(dialogKeyAction(press('Escape', { defaultPrevented: true }), on(1))).toBeNull()
    expect(dialogKeyAction(press('Tab', { defaultPrevented: true }), on(2))).toBeNull()
  })

  it('goes round from the last element to the first and back', () => {
    expect(dialogKeyAction(press('Tab'), on(2))).toBe('first')
    expect(dialogKeyAction(press('Tab', { shiftKey: true }), on(0))).toBe('last')
  })

  it('lets the browser move focus between elements in the dialog', () => {
    expect(dialogKeyAction(press('Tab'), on(0))).toBeNull()
    expect(dialogKeyAction(press('Tab', { shiftKey: true }), on(2))).toBeNull()
    expect(dialogKeyAction(press('Tab'), on(-1))).toBeNull()
  })

  it('brings focus back when it is outside', () => {
    expect(dialogKeyAction(press('Tab'), outside)).toBe('first')
    expect(dialogKeyAction(press('Tab', { shiftKey: true }), outside)).toBe('last')
  })

  it('keeps focus on a dialog with nothing to focus', () => {
    expect(dialogKeyAction(press('Tab'), { items: 0, at: -1, inside: false })).toBe('dialog')
  })

  it('ignores other keys', () => {
    expect(dialogKeyAction(press('Enter'), on(0))).toBeNull()
    expect(dialogKeyAction(press('a'), outside)).toBeNull()
  })

  it('keeps every key from what is behind the dialog', () => {
    const stopPropagation = vi.fn()
    keepKeysInDialog({ stopPropagation, nativeEvent: {} } as unknown as ReactKeyboardEvent)
    expect(stopPropagation).toHaveBeenCalledOnce()
  })
})
