import type { ComponentPropsWithoutRef, ReactNode } from 'react'
import { useSlidingPill } from '@/lib/useSlidingPill'

interface Props extends Omit<ComponentPropsWithoutRef<'div'>, 'role' | 'children'> {
  /** The chosen option, or an empty text. */
  value: string
  markerClass?: string
  /** What the marker shows inside itself. */
  mark?: ReactNode
  /** Each option hands its element over, so that the marker knows where to go. */
  children: (register: ReturnType<typeof useSlidingPill>['registerItem']) => ReactNode
}

/** Radio buttons that share one filled shape, which slides to the chosen one, also to another row. */
export function ChoiceGroup({ value, markerClass = 'rounded-md bg-action', mark, className = '', children, ...group }: Readonly<Props>) {
  const { containerRef, registerItem, markerStyle, markerClass: motion } = useSlidingPill(value || undefined, { followsRows: true })
  return (
    <div {...group} ref={containerRef} role="radiogroup" className={`relative has-[input:disabled]:opacity-55 ${className}`}>
      <span aria-hidden="true" style={markerStyle} className={`pointer-events-none absolute top-0 left-0 flex items-center justify-center ${motion} ${markerClass}`}>
        {mark}
      </span>
      {children(registerItem)}
    </div>
  )
}
