import type { KeyboardEvent } from 'react'

/** Arrow, Home and End keys move focus between the buttons of a group; with activate, the focused one is also chosen. */
export function arrowNav(e: KeyboardEvent<HTMLElement>, activate = false) {
  if (!['ArrowRight', 'ArrowLeft', 'Home', 'End'].includes(e.key)) return
  const items = Array.from(e.currentTarget.querySelectorAll<HTMLButtonElement>('button:not(:disabled)'))
  const i = items.indexOf(document.activeElement as HTMLButtonElement)
  if (i < 0) return
  e.preventDefault()
  const next =
    e.key === 'Home' ? 0 : e.key === 'End' ? items.length - 1 : (i + (e.key === 'ArrowRight' ? 1 : -1) + items.length) % items.length
  items[next].focus()
  if (activate) items[next].click()
}
