import type { KeyboardEvent } from 'react'

/** Arrow, Home and End keys move focus between the buttons of a group; with activate, the focused one is also chosen. */
export function arrowNav(e: KeyboardEvent<HTMLElement>, activate = false) {
  if (e.defaultPrevented || e.nativeEvent?.isComposing || e.altKey || e.ctrlKey || e.metaKey) return
  const isRadioGroup = e.currentTarget.getAttribute('role') === 'radiogroup'
  const rtl = typeof getComputedStyle === 'function' && getComputedStyle(e.currentTarget).direction === 'rtl'
  const forwardKey = rtl ? 'ArrowLeft' : 'ArrowRight'
  const backwardKey = rtl ? 'ArrowRight' : 'ArrowLeft'
  const isNext = e.key === forwardKey || (isRadioGroup && e.key === 'ArrowDown')
  const isPrev = e.key === backwardKey || (isRadioGroup && e.key === 'ArrowUp')
  if (!isNext && !isPrev && e.key !== 'Home' && e.key !== 'End') return
  const items = Array.from(
    e.currentTarget.querySelectorAll<HTMLButtonElement>('button:not(:disabled):not([aria-disabled="true"])'),
  ).filter((el) => !el.closest('[inert], [hidden], [aria-hidden="true"]'))
  const i = items.indexOf(document.activeElement as HTMLButtonElement)
  if (i < 0) return
  e.preventDefault()
  const next =
    e.key === 'Home' ? 0 : e.key === 'End' ? items.length - 1 : (i + (isNext ? 1 : -1) + items.length) % items.length
  if (next === i) return
  items[next].focus()
  if (activate) items[next].click()
}
