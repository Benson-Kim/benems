import { useLayoutEffect, useRef } from 'react'

type Key = string | number

/**
 * FLIP reordering: when the order of keyed items changes
 * (the signature), each item that stayed slides from its old place to its new
 * one. Positions are kept after every commit, so the next reorder knows where
 * each item was. Returns a ref-callback factory: ref={flip(key)}.
 */
export function useFlip(signature: string) {
  const els = useRef(new Map<Key, HTMLElement>())
  const tops = useRef(new Map<Key, number>())
  const last = useRef(signature)

  useLayoutEffect(() => {
    const before = tops.current
    const moved = last.current !== signature
    last.current = signature
    const now = new Map<Key, number>()
    els.current.forEach((el, key) => now.set(key, el.offsetTop))
    tops.current = now
    if (!moved) return
    els.current.forEach((el, key) => {
      const top = before.get(key)
      if (top === undefined) return
      const dy = top - (now.get(key) ?? top)
      if (Math.abs(dy) < 0.5) return
      el.style.transition = 'none'
      el.style.transform = `translateY(${dy}px)`
      void el.offsetHeight
      // the global reduced-motion rule shortens this to nothing
      el.style.transition = 'transform 260ms var(--ease-standard)'
      el.style.transform = ''
    })
  })

  return (key: Key) => (el: HTMLElement | null) => {
    if (el) els.current.set(key, el)
    else els.current.delete(key)
  }
}
