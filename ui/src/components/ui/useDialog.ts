import { useEffect, useEffectEvent, useId, useInsertionEffect, useRef, type KeyboardEvent as ReactKeyboardEvent } from 'react'
import { dialogKeyAction } from './dialogKeys'

const focusable =
  'a[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'

/** One key handler for each open dialog. Only the last, on top of the others, answers the keyboard. */
const openDialogs: ((e: KeyboardEvent) => void)[] = []
let savedBodyOverflow: string | null = null

const isVisibleFocusable = (el: HTMLElement) => {
  if (el.closest('[inert], [hidden], [aria-hidden="true"]')) return false
  const style = window.getComputedStyle(el)
  return style.display !== 'none' && style.visibility !== 'hidden'
}

const focusablesIn = (root: HTMLElement) => Array.from(root.querySelectorAll<HTMLElement>(focusable)).filter(isVisibleFocusable)

const sendToTopDialog = (e: KeyboardEvent) => openDialogs.at(-1)?.(e)

/**
 * The key handler for a dialog's outer element. Stopping the event keeps it from the row or card that rendered the
 * dialog, but also from the document's listener, so the dialog has to be given the key here.
 */
export const keepKeysInDialog = (e: ReactKeyboardEvent) => {
  e.stopPropagation()
  sendToTopDialog(e.nativeEvent)
}

export function useDialog(open: boolean, onClose: () => void) {
  const dialogRef = useRef<HTMLDivElement>(null)
  const bodyRef = useRef<HTMLDivElement>(null)
  const onCloseEvent = useEffectEvent(onClose)
  const triggerRef = useRef<HTMLElement | null>(null)
  const titleId = useId()

  // Runs in the commit mutation phase before React's layout-phase commitMount applies autoFocus inside the dialog.
  useInsertionEffect(() => {
    if (!open || typeof document === 'undefined') {
      triggerRef.current = null
      return
    }
    const active = document.activeElement
    triggerRef.current =
      active instanceof HTMLElement &&
      active !== document.body &&
      active !== document.documentElement &&
      !dialogRef.current?.contains(active)
        ? active
        : null
    return () => {
      triggerRef.current = null
    }
  }, [open])

  useEffect(() => {
    const dialog = dialogRef.current
    if (!open || !dialog) return
    const trigger = triggerRef.current

    if (openDialogs.length === 0) {
      savedBodyOverflow = document.body.style.overflow
      document.body.style.overflow = 'hidden'
    }
    if (!dialog.contains(document.activeElement)) {
      const first = bodyRef.current ? focusablesIn(bodyRef.current)[0] : undefined
      ;(first ?? dialog).focus()
    }

    const onKey = (e: KeyboardEvent) => {
      const items = focusablesIn(dialog)
      const active = document.activeElement
      const action = dialogKeyAction(e, {
        items: items.length,
        at: items.findIndex((item) => item === active),
        inside: active !== dialog && dialog.contains(active),
      })
      if (!action) return
      e.preventDefault()
      if (action === 'close') onCloseEvent()
      else if (action === 'first') items[0].focus()
      else if (action === 'last') items[items.length - 1].focus()
      else dialog.focus()
    }
    openDialogs.push(onKey)
    document.addEventListener('keydown', sendToTopDialog)

    return () => {
      const idx = openDialogs.indexOf(onKey)
      if (idx !== -1) openDialogs.splice(idx, 1)
      if (openDialogs.length === 0) {
        document.removeEventListener('keydown', sendToTopDialog)
        document.body.style.overflow = savedBodyOverflow ?? ''
        savedBodyOverflow = null
      }
      if (trigger?.isConnected && isVisibleFocusable(trigger) && !trigger.matches(':disabled')) {
        // The page has not moved since it was pressed, but focus on a button in a bar that stays in view would move it
        trigger.focus({ preventScroll: true })
      }
    }
  }, [open])

  return { dialogRef, bodyRef, titleId }
}
