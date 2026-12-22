import { useEffect, useEffectEvent, useId, useInsertionEffect, useRef } from 'react'

const focusable =
  'a[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'

const openDialogs: HTMLElement[] = []
let savedBodyOverflow: string | null = null

const isVisibleFocusable = (el: HTMLElement) => {
  if (el.closest('[inert], [hidden], [aria-hidden="true"]')) return false
  const style = window.getComputedStyle(el)
  return style.display !== 'none' && style.visibility !== 'hidden'
}

const focusablesIn = (root: HTMLElement) => Array.from(root.querySelectorAll<HTMLElement>(focusable)).filter(isVisibleFocusable)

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
    openDialogs.push(dialog)
    if (!dialog.contains(document.activeElement)) {
      const first = bodyRef.current ? focusablesIn(bodyRef.current)[0] : undefined
      ;(first ?? dialog).focus()
    }

    const onKey = (e: KeyboardEvent) => {
      if (openDialogs[openDialogs.length - 1] !== dialog) return
      if (e.key === 'Escape') {
        if (e.defaultPrevented) return
        e.preventDefault()
        onCloseEvent()
        return
      }
      if (e.key !== 'Tab') return
      const items = focusablesIn(dialog)
      if (items.length === 0) {
        e.preventDefault()
        dialog.focus()
        return
      }
      const first = items[0]
      const last = items[items.length - 1]
      const active = document.activeElement
      const inside = dialog.contains(active)
      if (e.shiftKey && (!inside || active === first || active === dialog)) {
        e.preventDefault()
        last.focus()
      } else if (!e.shiftKey && (!inside || active === last)) {
        e.preventDefault()
        first.focus()
      }
    }
    document.addEventListener('keydown', onKey)

    return () => {
      document.removeEventListener('keydown', onKey)
      const idx = openDialogs.indexOf(dialog)
      if (idx !== -1) openDialogs.splice(idx, 1)
      if (openDialogs.length === 0) {
        document.body.style.overflow = savedBodyOverflow ?? ''
        savedBodyOverflow = null
      }
      if (trigger?.isConnected && isVisibleFocusable(trigger) && !trigger.matches(':disabled')) {
        trigger.focus()
      }
    }
  }, [open])

  return { dialogRef, bodyRef, titleId }
}
