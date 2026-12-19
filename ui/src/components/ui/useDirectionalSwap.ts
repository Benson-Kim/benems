import { useEffect, useRef, useState, type CSSProperties } from 'react'

type Slide = { opacity: number; offset: number; transition: boolean }

const reducedMotion = () => globalThis.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false

/**
 * Swaps content with a directional slide: the old content
 * slides out one way, the update runs, and the new content slides in from the other side.
 * `swap(dir, update)` starts it; `style(transition)` goes on the moving element.
 */
export function useDirectionalSwap(axis: 'x' | 'y', distance: number, outMs: number) {
  const [slide, setSlide] = useState<Slide>({ opacity: 1, offset: 0, transition: true })
  const timer = useRef<number | undefined>(undefined)
  const pending = useRef<(() => void) | null>(null)
  useEffect(() => () => globalThis.clearTimeout(timer.current), [])

  const swap = (dir: -1 | 1, update: () => void) => {
    if (reducedMotion()) {
      update()
      return
    }
    // A swap started while another is mid-slide applies the earlier update at once, so quick
    // repeated clicks are never lost.
    globalThis.clearTimeout(timer.current)
    pending.current?.()
    pending.current = update
    setSlide({ opacity: 0, offset: dir * -distance, transition: true })
    timer.current = globalThis.setTimeout(() => {
      pending.current = null
      update()
      setSlide({ opacity: 0, offset: dir * distance, transition: false })
      requestAnimationFrame(() => requestAnimationFrame(() => setSlide({ opacity: 1, offset: 0, transition: true })))
    }, outMs)
  }

  const style = (transition: string): CSSProperties => ({
    opacity: slide.opacity,
    transform: axis === 'x' ? `translateX(${slide.offset}px)` : `translateY(${slide.offset}px)`,
    transition: slide.transition ? transition : 'none',
  })

  return { swap, style }
}
