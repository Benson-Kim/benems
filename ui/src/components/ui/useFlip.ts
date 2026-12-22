import { useCallback, useLayoutEffect, useRef } from 'react'

type Key = string | number

/** Reads the live Y translation (in px) of an element currently mid-transition. */
function currentTranslateY(el: HTMLElement): number {
  const transform = globalThis.getComputedStyle?.(el).transform
  if (!transform || transform === 'none') return 0
  if (typeof globalThis.DOMMatrixReadOnly === 'function') {
    const y = new globalThis.DOMMatrixReadOnly(transform).m42
    return Number.isFinite(y) ? y : 0
  }
  const m3d = /^matrix3d\(([^)]+)\)$/.exec(transform)
  if (m3d) {
    const y = Number(m3d[1].split(',')[13])
    return Number.isFinite(y) ? y : 0
  }
  const m2d = /^matrix\(([^)]+)\)$/.exec(transform)
  if (m2d) {
    const y = Number(m2d[1].split(',')[5])
    return Number.isFinite(y) ? y : 0
  }
  return 0
}

/**
 * FLIP reordering: when the order of keyed items changes
 * (the signature), each item that stayed slides from its old place to its new
 * one. Positions are kept after every commit and refreshed on container resize,
 * so the next reorder knows where each item was. Returns a ref-callback factory: ref={flip(key)}.
 */
export function useFlip(signature: string) {
  const els = useRef<Map<Key, HTMLElement> | null>(null)
  const tops = useRef<Map<Key, number> | null>(null)
  const callbacks = useRef<Map<Key, (el: HTMLElement | null) => () => void> | null>(null)
  const last = useRef(signature)

  useLayoutEffect(() => {
    callbacks.current?.forEach((_, key) => {
      if (!els.current?.has(key)) callbacks.current?.delete(key)
    })
    const before = tops.current
    const moved = last.current !== signature
    last.current = signature
    const now = new Map<Key, number>()
    els.current?.forEach((el, key) => {
      if (el.isConnected && el.offsetParent !== null) now.set(key, el.offsetTop)
    })
    tops.current = now

    let activeCount = 0
    let resizeDirty = false
    const refreshTops = () => {
      const fresh = new Map<Key, number>()
      els.current?.forEach((el, key) => {
        if (el.isConnected && el.offsetParent !== null) fresh.set(key, el.offsetTop)
      })
      if (fresh.size > 0) tops.current = fresh
    }

    let ro: ResizeObserver | undefined
    if (typeof globalThis.ResizeObserver === 'function' && els.current && els.current.size > 0) {
      const firstEl = els.current.values().next().value
      const observed =
        firstEl?.offsetParent instanceof Element
          ? firstEl.offsetParent
          : (firstEl?.closest('table') ?? firstEl?.parentElement)
      if (observed instanceof Element) {
        // ResizeObserver always fires an initial notification on observe(); skip it because
        // `tops.current` was just measured above (prevents false resizeDirty on every reorder).
        let roInitialized = false
        ro = new globalThis.ResizeObserver(() => {
          if (!roInitialized) {
            roInitialized = true
            return
          }
          if (activeCount > 0) {
            resizeDirty = true
            return
          }
          refreshTops()
        })
        ro.observe(observed)
      }
    }

    if (!moved || !before || globalThis.matchMedia?.('(prefers-reduced-motion: reduce)').matches) {
      return () => {
        ro?.disconnect()
      }
    }

    const moving: Array<{ key: Key; el: HTMLElement }> = []
    els.current?.forEach((el, key) => {
      const top = before.get(key)
      const nextTop = now.get(key)
      if (top === undefined || nextTop === undefined) return
      const dy = top - nextTop
      if (!Number.isFinite(dy) || Math.abs(dy) < 0.5) return
      el.style.transition = 'none'
      el.style.transform = `translateY(${dy}px)`
      moving.push({ key, el })
    })
    if (moving.length === 0) {
      return () => {
        ro?.disconnect()
      }
    }

    // One layout flush commits the inverted transforms for every moving row at once.
    void moving[0].el.offsetHeight
    activeCount = moving.length
    const active: Array<{ key: Key; el: HTMLElement; isCleared: () => boolean; clear: () => void }> = []
    moving.forEach(({ key, el }) => {
      el.style.transition = 'transform 260ms var(--ease-standard)'
      el.style.transform = ''
      let cleared = false
      const clear = () => {
        if (cleared) return
        cleared = true
        activeCount = Math.max(0, activeCount - 1)
        el.style.transition = ''
        el.style.transform = ''
        el.removeEventListener('transitionend', onEnd)
        el.removeEventListener('transitioncancel', onEnd)
        globalThis.clearTimeout(timer)
        if (activeCount === 0 && resizeDirty) {
          resizeDirty = false
          refreshTops()
        }
      }
      const onEnd = (e: TransitionEvent) => {
        if (e.target === el && e.propertyName === 'transform' && !e.pseudoElement) clear()
      }
      el.addEventListener('transitionend', onEnd)
      el.addEventListener('transitioncancel', onEnd)
      const timer = globalThis.setTimeout(clear, 340)
      active.push({ key, el, isCleared: () => cleared, clear })
    })

    return () => {
      ro?.disconnect()
      resizeDirty = false
      // Phase 1 (reads): capture live visual Y offsets before resetting inline styles so an
      // interrupted reorder continues smoothly from each row's mid-flight position.
      const interrupted: Array<{ key: Key; ty: number }> = []
      active.forEach(({ key, el, isCleared }) => {
        if (isCleared() || !el.isConnected) return
        const ty = currentTranslateY(el)
        if (ty !== 0) interrupted.push({ key, ty })
      })
      interrupted.forEach(({ key, ty }) => {
        const recorded = tops.current?.get(key)
        if (recorded !== undefined) tops.current?.set(key, recorded + ty)
      })
      // Phase 2 (writes): clear transitions, transforms, listeners, and fallback timers.
      active.forEach(({ clear }) => clear())
    }
  }, [signature])

  return useCallback((key: Key) => {
    const map = (callbacks.current ??= new Map())
    let cb = map.get(key)
    if (!cb) {
      const refCb = (el: HTMLElement | null) => {
        if (el) {
          ;(els.current ??= new Map()).set(key, el)
          ;(callbacks.current ??= new Map()).set(key, refCb)
        }
        return () => {
          if (els.current?.get(key) === el) els.current.delete(key)
          if (callbacks.current?.get(key) === refCb) callbacks.current.delete(key)
        }
      }
      cb = refCb
      map.set(key, cb)
    }
    return cb
  }, [])
}
