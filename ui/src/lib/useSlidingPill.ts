import { useEffect, useLayoutEffect, useRef, useState } from 'react'

type Box = { width: number; x: number; opacity: number }

/** Position of a marker (underline or pill) that slides to the active item of a group. */
export function useSlidingPill<E extends HTMLElement = HTMLDivElement>(activeKey: string | number | undefined) {
  const containerRef = useRef<E | null>(null)
  const itemRefs = useRef(new Map<string | number, HTMLElement>())
  const observer = useRef<ResizeObserver | null>(null)
  const measureRef = useRef<() => void>(() => {})
  const [box, setBox] = useState<Box>({ width: 0, x: 0, opacity: 0 })
  // Glide only once the marker has been placed, so it never sweeps in from the left edge.
  const [glide, setGlide] = useState(false)

  // Measure after every render: the group can appear, fill or reflow without the active key changing.
  useLayoutEffect(() => {
    const measure = () => {
      const container = containerRef.current
      const active = activeKey === undefined ? undefined : itemRefs.current.get(activeKey)
      let next: Box = { width: 0, x: 0, opacity: 0 }
      if (container && active) {
        const c = container.getBoundingClientRect()
        const a = active.getBoundingClientRect()
        next = { width: a.width, x: a.left - c.left - container.clientLeft + container.scrollLeft, opacity: 1 }
      }
      setBox((prev) =>
        prev.width === next.width && prev.x === next.x && prev.opacity === next.opacity ? prev : next,
      )
    }
    measureRef.current = measure
    measure()
    // Fonts finishing loading change sizes without a render; watch the live elements for that.
    observer.current ??= new ResizeObserver(() => measureRef.current())
    if (containerRef.current) observer.current.observe(containerRef.current)
    const active = activeKey === undefined ? undefined : itemRefs.current.get(activeKey)
    if (active) observer.current.observe(active)
  })

  useEffect(() => () => observer.current?.disconnect(), [])

  const placed = box.opacity === 1
  useEffect(() => {
    if (!placed || glide) return
    const frame = requestAnimationFrame(() => setGlide(true))
    return () => cancelAnimationFrame(frame)
  }, [placed, glide])

  const registerItem = (key: string | number) => (el: HTMLElement | null) => {
    if (el) itemRefs.current.set(key, el)
    else itemRefs.current.delete(key)
  }

  const markerStyle = { width: box.width, transform: `translateX(${box.x}px)`, opacity: box.opacity }

  return { containerRef, registerItem, markerStyle, markerClass: glide ? 'pill-glide' : '' }
}
