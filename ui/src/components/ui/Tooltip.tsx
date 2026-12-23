import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'

const openDelay = 400 // the first tooltip waits
const coolDown = 300 // after leaving, how long the next one still shows at once
const gap = 8
const edge = 8

interface Tip {
  text: string
  x: number // centre of the anchor
  y: number // top of the anchor, or its bottom when shown below
  below: boolean
  open: boolean
  slide: boolean // move from the last anchor instead of appearing in place
}

/**
 * Shows a tooltip for any element with data-tooltip, on hover or keyboard focus.
 * Mount it once. The first tooltip waits a moment; while one is showing (and for a
 * short time after), the next shows at once and slides over from the last anchor.
 */
export function TooltipLayer() {
  const [tip, setTip] = useState<Tip | null>(null)
  const ref = useRef<HTMLDivElement>(null)

  useEffect(() => {
    let anchor: HTMLElement | null = null
    let warm = false
    let openTimer = 0
    let coolTimer = 0
    let raf1 = 0
    let raf2 = 0

    const show = (el: HTMLElement) => {
      const text = el.dataset.tooltip?.trim() ?? ''
      if (!text) return
      window.clearTimeout(openTimer)
      window.clearTimeout(coolTimer)
      cancelAnimationFrame(raf1)
      cancelAnimationFrame(raf2)
      anchor = el
      const measure = () => {
        const r = el.getBoundingClientRect()
        const below = r.top < 40 // no room above, e.g. the top bar
        return { text, x: r.left + r.width / 2, y: below ? r.bottom : r.top, below }
      }
      if (warm) setTip({ ...measure(), open: true, slide: true })
      else
        openTimer = window.setTimeout(() => {
          if (!el.isConnected || anchor !== el) return
          warm = true
          // Place it closed first, then open on the next frame so it fades and scales in
          setTip({ ...measure(), open: false, slide: false })
          raf1 = requestAnimationFrame(() => {
            raf2 = requestAnimationFrame(() => setTip((t) => (t ? { ...t, open: true } : t)))
          })
        }, openDelay)
    }

    const hide = () => {
      window.clearTimeout(openTimer)
      window.clearTimeout(coolTimer)
      cancelAnimationFrame(raf1)
      cancelAnimationFrame(raf2)
      anchor = null
      setTip((t) => (t && t.open ? { ...t, open: false } : t))
      coolTimer = window.setTimeout(() => {
        warm = false
        setTip((t) => (t && !t.open ? null : t))
      }, coolDown)
    }

    const target = (e: Event) => (e.target as Element | null)?.closest?.<HTMLElement>('[data-tooltip]') ?? null

    const onOver = (e: PointerEvent) => {
      if (e.pointerType === 'touch') return
      const el = target(e)
      if (el && el !== anchor) show(el)
    }
    const onOut = (e: PointerEvent) => {
      if (anchor && !anchor.contains(e.relatedTarget as Node | null)) hide()
    }
    const onFocus = (e: FocusEvent) => {
      const el = target(e)
      if (el?.matches(':focus-visible')) show(el)
    }
    const onBlur = () => anchor && hide()
    // A click, a key press or a scroll means the person has moved on
    const dismiss = () => {
      if (anchor) hide()
    }

    document.addEventListener('pointerover', onOver)
    document.addEventListener('pointerout', onOut)
    document.addEventListener('focusin', onFocus)
    document.addEventListener('focusout', onBlur)
    document.addEventListener('pointerdown', dismiss, true)
    document.addEventListener('keydown', dismiss, true)
    window.addEventListener('scroll', dismiss, true)
    return () => {
      window.clearTimeout(openTimer)
      window.clearTimeout(coolTimer)
      cancelAnimationFrame(raf1)
      cancelAnimationFrame(raf2)
      document.removeEventListener('pointerover', onOver)
      document.removeEventListener('pointerout', onOut)
      document.removeEventListener('focusin', onFocus)
      document.removeEventListener('focusout', onBlur)
      document.removeEventListener('pointerdown', dismiss, true)
      document.removeEventListener('keydown', dismiss, true)
      window.removeEventListener('scroll', dismiss, true)
    }
  }, [])

  const tipX = tip?.x
  const tipText = tip?.text

  // Keep the tooltip inside the window near the left and right edges
  useLayoutEffect(() => {
    const el = ref.current
    if (!el || tipX === undefined || tipText === undefined) return
    const half = el.offsetWidth / 2
    const min = edge + half
    const max = window.innerWidth - edge - half
    const clamped = min > max ? window.innerWidth / 2 : Math.min(Math.max(tipX, min), max)
    el.style.marginLeft = `${clamped - tipX}px`
  }, [tipX, tipText])

  if (!tip || typeof document === 'undefined' || !document.body) return null

  const move = 'left 100ms var(--ease-standard), top 100ms var(--ease-standard)'
  return createPortal(
    <div
      ref={ref}
      aria-hidden="true"
      className="pointer-events-none fixed z-[70] whitespace-nowrap rounded-md bg-ink px-2.5 py-1 text-xs font-medium text-white shadow-sm"
      style={{
        left: tip.x,
        top: tip.below ? tip.y + gap : tip.y - gap,
        opacity: tip.open ? 1 : 0,
        transform: `translate(-50%, ${tip.below ? '0' : '-100%'}) scale(${tip.open ? 1 : 0.97})`,
        transition: `opacity 100ms ease, transform 100ms var(--ease-standard)${tip.slide ? `, ${move}` : ''}`,
      }}
    >
      {tip.text}
    </div>,
    document.body,
  )
}
