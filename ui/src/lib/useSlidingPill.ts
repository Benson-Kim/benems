import { useCallback, useEffect, useEffectEvent, useLayoutEffect, useRef, useState } from 'react'

export type PillBox = { width: number; x: number; opacity: number }

export type RectLike = { left: number; width: number }

export type ContainerMetrics = {
  offsetWidth: number
  clientLeft: number
  clientWidth: number
  scrollLeft: number
  scrollWidth: number
}

export const initialPillBox: PillBox = { width: 0, x: 0, opacity: 0 }

function resolveScaleX(containerRectWidth: number, offsetWidth: number): number {
  // Ignore sub-pixel rounding noise between fractional getBoundingClientRect().width and integer offsetWidth.
  const rawScale =
    offsetWidth > 0 && Math.abs(containerRectWidth - offsetWidth) > 0.5
      ? containerRectWidth / offsetWidth
      : 1
  return Number.isFinite(rawScale) && rawScale > 0 ? rawScale : 1
}

/** Pure geometry calculation for the sliding marker box relative to its container's padding box. */
export function computePillBox(
  containerRect: RectLike,
  itemRect: RectLike,
  metrics: Pick<ContainerMetrics, 'offsetWidth' | 'clientLeft' | 'scrollLeft'>,
): PillBox {
  if (containerRect.width <= 0 || itemRect.width <= 0) return initialPillBox
  const scaleX = resolveScaleX(containerRect.width, metrics.offsetWidth)
  const width = itemRect.width / scaleX
  const x = (itemRect.left - containerRect.left) / scaleX - metrics.clientLeft + metrics.scrollLeft
  if (!Number.isFinite(width) || width <= 0 || !Number.isFinite(x)) return initialPillBox
  return { width, x, opacity: 1 }
}

type Marker = PillBox & { height: number; y: number }

const hidden: Marker = { ...initialPillBox, height: 0, y: 0 }

/** The same calculation from the top, for options that take more than one row. */
export function computeRows(containerRect: DOMRectReadOnly, itemRect: DOMRectReadOnly, metrics: Pick<HTMLElement, 'offsetHeight' | 'clientTop' | 'scrollTop'>): Pick<Marker, 'height' | 'y'> {
  const { width, x } = computePillBox(
    { left: containerRect.top, width: containerRect.height },
    { left: itemRect.top, width: itemRect.height },
    { offsetWidth: metrics.offsetHeight, clientLeft: metrics.clientTop, scrollLeft: metrics.scrollTop },
  )
  return { height: width, y: x }
}

const isSamePlace = (a: Marker, b: Marker) =>
  a.opacity === b.opacity && (['width', 'x', 'height', 'y'] as const).every((side) => Math.abs(a[side] - b[side]) < 0.01)

/** Pure horizontal scroll target (LTR and RTL) to bring an item into view inside its container, or null if no scroll is needed. */
export function computeScrollTarget(
  containerRect: RectLike,
  itemRect: RectLike,
  metrics: ContainerMetrics,
  rtl = false,
  pad = 8,
): number | null {
  const maxScroll = metrics.scrollWidth - metrics.clientWidth
  if (maxScroll <= 0 || containerRect.width <= 0 || itemRect.width <= 0) return null
  const scaleX = resolveScaleX(containerRect.width, metrics.offsetWidth)
  const itemLeft = (itemRect.left - containerRect.left) / scaleX - metrics.clientLeft + metrics.scrollLeft
  const itemRight = itemLeft + itemRect.width / scaleX
  if (!Number.isFinite(itemLeft) || !Number.isFinite(itemRight)) return null
  const viewLeft = metrics.scrollLeft
  const viewRight = viewLeft + metrics.clientWidth
  const nextLeft =
    itemLeft < viewLeft
      ? itemLeft - pad
      : itemRight > viewRight
        ? itemRight - metrics.clientWidth + pad
        : null
  if (nextLeft === null) return null
  const minScroll = rtl ? -maxScroll : 0
  const upperScroll = rtl ? 0 : maxScroll
  const clamped = Math.max(minScroll, Math.min(nextLeft, upperScroll))
  return Math.abs(clamped - viewLeft) < 0.5 ? null : clamped
}

/**
 * Position of a marker (underline or pill) that slides to the active item of a group. With `followsRows` it also takes
 * the item's height and place from the top; without, the marker's own class sets those.
 */
export function useSlidingPill<E extends HTMLElement = HTMLDivElement>(activeKey: string | number | undefined, { followsRows = false } = {}) {
  const containerRef = useRef<E | null>(null)
  const prevContainerRef = useRef<E | null>(null)
  const itemRefs = useRef<Map<string | number, HTMLElement> | null>(null)
  const callbacks = useRef<Map<string | number, (el: HTMLElement | null) => (() => void) | void> | null>(null)
  const roState = useRef<{ ro: ResizeObserver; observed: Set<HTMLElement> } | null>(null)
  const [box, setBox] = useState<Marker>(hidden)
  // Glide only once the marker has been placed, so it never sweeps in from the left edge.
  const [glide, setGlide] = useState(false)
  const [containerEpoch, setContainerEpoch] = useState(0)

  const measure = useEffectEvent(() => {
    const container = containerRef.current
    if (prevContainerRef.current !== null && prevContainerRef.current !== container) {
      setGlide(false)
      setContainerEpoch((n) => n + 1)
    }
    prevContainerRef.current = container
    const active = activeKey === undefined ? undefined : itemRefs.current?.get(activeKey)
    let next = hidden
    if (container && active && container.contains(active)) {
      const [around, item] = [container.getBoundingClientRect(), active.getBoundingClientRect()]
      next = { ...hidden, ...computePillBox(around, item, container), ...(followsRows ? computeRows(around, item, container) : {}) }
    }
    if (next.opacity === 0) setGlide(false)
    setBox((prev) => (isSamePlace(prev, next) ? prev : next))
  })

  // Measure after every render: the group can appear, fill or reflow without the active key changing.
  useLayoutEffect(() => {
    callbacks.current?.forEach((_, key) => {
      if (!itemRefs.current?.has(key)) callbacks.current?.delete(key)
    })
    measure()
    // Fonts finishing loading or sibling badges changing size can shift the active item without a render.
    if (typeof ResizeObserver === 'undefined') return
    const container = containerRef.current
    const targets = new Set<HTMLElement>()
    if (container) targets.add(container)
    itemRefs.current?.forEach((el) => targets.add(el))
    const state = roState.current
    if (targets.size === 0) {
      if (state && state.observed.size > 0) {
        state.ro.disconnect()
        state.observed.clear()
      }
      return
    }
    const nextState = state ?? (roState.current = { ro: new ResizeObserver(() => measure()), observed: new Set() })
    nextState.observed.forEach((el) => {
      if (!targets.has(el)) {
        nextState.ro.unobserve(el)
        nextState.observed.delete(el)
      }
    })
    targets.forEach((el) => {
      if (!nextState.observed.has(el)) {
        nextState.ro.observe(el)
        nextState.observed.add(el)
      }
    })
  })

  useLayoutEffect(
    () => () => {
      const state = roState.current
      if (!state) return
      state.ro.disconnect()
      state.observed.clear()
    },
    [],
  )

  useEffect(() => {
    if (typeof document === 'undefined' || !('fonts' in document) || !document.fonts) return
    const fonts = document.fonts
    let cancelled = false
    const onDone = () => {
      if (!cancelled) measure()
    }
    if (fonts.ready) void fonts.ready.then(onDone, () => undefined)
    fonts.addEventListener?.('loadingdone', onDone)
    return () => {
      cancelled = true
      fonts.removeEventListener?.('loadingdone', onDone)
    }
  }, [])

  // Re-measure once an enclosing Modal, SidePanel, TabPanel or transformed ancestor finishes animating/transitioning.
  useEffect(() => {
    if (typeof document === 'undefined') return
    const onAnimationEnd = (e: AnimationEvent) => {
      const container = containerRef.current
      if (container && e.target instanceof Node && e.target.contains(container)) {
        measure()
      }
    }
    const onTransitionEnd = (e: TransitionEvent) => {
      if (e.propertyName !== 'transform') return
      const container = containerRef.current
      if (container && e.target instanceof Node && e.target.contains(container)) {
        measure()
      }
    }
    document.addEventListener('animationend', onAnimationEnd)
    document.addEventListener('transitionend', onTransitionEnd)
    return () => {
      document.removeEventListener('animationend', onAnimationEnd)
      document.removeEventListener('transitionend', onTransitionEnd)
    }
  }, [])

  const placed = box.opacity === 1
  useEffect(() => {
    if (!placed || glide || typeof requestAnimationFrame === 'undefined') return
    let inner: number | null = null
    // Double rAF guarantees the initial placement paints before transitions are enabled.
    const outer = requestAnimationFrame(() => {
      inner = requestAnimationFrame(() => setGlide(true))
    })
    return () => {
      cancelAnimationFrame(outer)
      if (inner !== null) cancelAnimationFrame(inner)
    }
  }, [placed, glide, containerEpoch])

  const registerItem = useCallback((key: string | number) => {
    const map = (callbacks.current ??= new Map())
    let cb = map.get(key)
    if (!cb) {
      const refCb = (el: HTMLElement | null) => {
        if (!el) return
        ;(itemRefs.current ??= new Map()).set(key, el)
        ;(callbacks.current ??= new Map()).set(key, refCb)
        return () => {
          if (itemRefs.current?.get(key) === el) itemRefs.current.delete(key)
          if (callbacks.current?.get(key) === refCb) callbacks.current.delete(key)
        }
      }
      cb = refCb
      map.set(key, cb)
    }
    return cb
  }, [])

  const getItem = useCallback((key: string | number) => itemRefs.current?.get(key), [])

  /** Scrolls only the pill container horizontally so the item is visible without hijacking vertical page scroll. */
  const scrollItemIntoView = useCallback((key: string | number, behavior: ScrollBehavior = 'auto') => {
    const container = containerRef.current
    const item = itemRefs.current?.get(key)
    if (!container || !item || !container.contains(item)) return
    const rtl = typeof getComputedStyle === 'function' && getComputedStyle(container).direction === 'rtl'
    const target = computeScrollTarget(container.getBoundingClientRect(), item.getBoundingClientRect(), container, rtl)
    if (target === null) return
    if (typeof container.scrollTo === 'function') {
      container.scrollTo({ left: target, behavior })
    } else {
      container.scrollLeft = target
    }
  }, [])

  const markerStyle = {
    width: box.width,
    transform: followsRows ? `translate(${box.x}px, ${box.y}px)` : `translateX(${box.x}px)`,
    opacity: box.opacity,
    ...(followsRows && { height: box.height }),
  }

  return { containerRef, registerItem, getItem, scrollItemIntoView, markerStyle, markerClass: glide ? 'pill-glide' : '' }
}
