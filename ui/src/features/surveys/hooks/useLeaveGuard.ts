import { useEffect, useRef, useState } from 'react'

const isPlainClick = (event: MouseEvent) => event.button === 0 && !event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey

/** Holds back a click on a link that would drop unsaved work, until the person says so. */
export function useLeaveGuard(isDirty: boolean) {
  const [link, setLink] = useState<HTMLAnchorElement | null>(null)
  const isAllowed = useRef(false)

  useEffect(() => {
    if (!isDirty) return
    const closing = (event: BeforeUnloadEvent) => event.preventDefault()
    const clicked = (event: MouseEvent) => {
      const target = event.target instanceof Element ? event.target.closest('a') : null
      if (isAllowed.current || !target?.href || target.target === '_blank' || !isPlainClick(event)) return
      event.preventDefault()
      event.stopPropagation()
      setLink(target)
    }
    window.addEventListener('beforeunload', closing)
    // Before the router's own handler, which would already have left the page
    document.addEventListener('click', clicked, true)
    return () => {
      window.removeEventListener('beforeunload', closing)
      document.removeEventListener('click', clicked, true)
    }
  }, [isDirty])

  return {
    isAsking: link !== null,
    stay: () => setLink(null),
    leave: () => {
      isAllowed.current = true
      setLink(null)
      link?.click()
    },
  }
}
