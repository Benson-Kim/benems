import { useEffect, useId, useInsertionEffect, useRef } from 'react'

const focusable =
  'a[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'

const openDialogs: HTMLElement[] = []

const focusablesIn = (root: HTMLElement) => Array.from(root.querySelectorAll<HTMLElement>(focusable))

export function useDialog(open: boolean, onClose: () => void) {
  const dialogRef = useRef<HTMLDivElement>(null)
  const bodyRef = useRef<HTMLDivElement>(null)
  const onCloseRef = useRef(onClose)
  const triggerRef = useRef<HTMLElement | null>(null)
  const titleId = useId()

  useEffect(() => {
    onCloseRef.current = onClose
  })

  // Runs before React applies autoFocus inside the dialog, so the trigger is still focused.
  useInsertionEffect(() => {
    if (open) triggerRef.current = document.activeElement instanceof HTMLElement ? document.activeElement : null
  }, [open])

  useEffect(() => {
    const dialog = dialogRef.current
    if (!open || !dialog) return
    const trigger = triggerRef.current

    openDialogs.push(dialog)
    document.body.style.overflow = 'hidden'
    if (!dialog.contains(document.activeElement)) {
      const first = bodyRef.current ? focusablesIn(bodyRef.current)[0] : undefined
      ;(first ?? dialog).focus()
    }

    const onKey = (e: KeyboardEvent) => {
      if (openDialogs[openDialogs.length - 1] !== dialog) return
      if (e.key === 'Escape') {
        e.preventDefault()
        onCloseRef.current()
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
      openDialogs.splice(openDialogs.indexOf(dialog), 1)
      if (openDialogs.length === 0) document.body.style.overflow = ''
      if (trigger?.isConnected) trigger.focus()
    }
  }, [open])

  return { dialogRef, bodyRef, titleId }
}
