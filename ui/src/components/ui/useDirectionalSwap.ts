import { useCallback, useEffect, useRef, useState, type CSSProperties } from 'react'

type Slide = { opacity: number; offset: number; transition: boolean }

const initialSlide: Slide = { opacity: 1, offset: 0, transition: true }

const reducedMotion = () => globalThis.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false

/**
 * Swaps content with a directional slide: the old content
 * slides out one way, the update runs, and the new content slides in from the other side.
 * `swap(dir, update)` starts it; `cancel()` aborts an in-flight swap without running its update;
 * `style(transition)` goes on the moving element.
 */
export function useDirectionalSwap(axis: 'x' | 'y', distance: number, outMs: number) {
  const safeDistance = Number.isFinite(distance) ? distance : 0
  const [slide, setSlide] = useState<Slide>(initialSlide)
  const swapRef = useRef<{
    seq: number
    timer?: ReturnType<typeof globalThis.setTimeout>
    raf1: number
    raf2: number
    pending: (() => void) | null
  }>({
    seq: 0,
    raf1: 0,
    raf2: 0,
    pending: null,
  })

  const cancelTimers = useCallback(() => {
    const state = swapRef.current
    if (state.timer !== undefined) {
      globalThis.clearTimeout(state.timer)
      state.timer = undefined
    }
    if (typeof globalThis.cancelAnimationFrame === 'function') {
      if (state.raf1) globalThis.cancelAnimationFrame(state.raf1)
      if (state.raf2) globalThis.cancelAnimationFrame(state.raf2)
    }
    state.raf1 = 0
    state.raf2 = 0
  }, [])

  useEffect(
    () => () => {
      swapRef.current.seq += 1
      cancelTimers()
      swapRef.current.pending = null
    },
    [cancelTimers],
  )

  const cancel = useCallback(() => {
    const state = swapRef.current
    state.seq += 1
    cancelTimers()
    state.pending = null
    setSlide(initialSlide)
  }, [cancelTimers])

  const swap = useCallback(
    (dir: -1 | 1, update: () => void) => {
      const state = swapRef.current
      const seq = ++state.seq
      cancelTimers()
      const prev = state.pending
      state.pending = null
      if (prev) {
        try {
          prev()
        } catch (err) {
          setSlide(initialSlide)
          throw err
        }
        // If the flushed callback re-entrantly called swap() or cancel(), do not clobber it.
        if (state.seq !== seq) return
      }

      if (reducedMotion() || !(Number.isFinite(outMs) && outMs > 0)) {
        setSlide(initialSlide)
        update()
        return
      }

      // A swap started while another is mid-slide applies the earlier update at once, so quick
      // repeated clicks are never lost.
      state.pending = update
      setSlide({ opacity: 0, offset: dir * -safeDistance, transition: true })
      state.timer = globalThis.setTimeout(() => {
        if (state.seq !== seq) return
        state.timer = undefined
        state.pending = null
        try {
          update()
        } catch (err) {
          setSlide(initialSlide)
          throw err
        }
        if (state.seq !== seq) return
        if (reducedMotion() || typeof globalThis.requestAnimationFrame !== 'function') {
          setSlide(initialSlide)
          return
        }
        setSlide({ opacity: 0, offset: dir * safeDistance, transition: false })
        state.raf1 = globalThis.requestAnimationFrame(() => {
          if (state.seq !== seq) return
          state.raf1 = 0
          state.raf2 = globalThis.requestAnimationFrame(() => {
            if (state.seq !== seq) return
            state.raf2 = 0
            setSlide(initialSlide)
          })
        })
      }, outMs)
    },
    [cancelTimers, safeDistance, outMs],
  )

  const style = useCallback(
    (transition: string): CSSProperties => ({
      opacity: slide.opacity,
      transform: axis === 'x' ? `translateX(${slide.offset}px)` : `translateY(${slide.offset}px)`,
      transition: slide.transition ? transition : 'none',
    }),
    [axis, slide],
  )

  return { swap, cancel, style }
}
