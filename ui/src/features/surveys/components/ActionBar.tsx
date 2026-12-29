import type { ReactNode } from 'react'
import { Button } from '@/components/ui/Button'
import { thumbClass } from './choiceStyles'

interface Props {
  onBack?: () => void
  /** While leaving the questions on the page would lose something. */
  isHeld?: boolean
  /** Where the answers are now. */
  status?: ReactNode
  /** Sits at the end of a scrolling page or panel; the negative offset undoes its padding. */
  offset: string
  children: ReactNode
}

/** The way on, always in view at the bottom. */
export function ActionBar({ onBack, isHeld, status, offset, children }: Readonly<Props>) {
  return (
    <div className={`action-bar z-10 tall:sticky flex flex-wrap items-center gap-2 border-t border-line bg-surface px-4 py-3 ${offset}`}>
      {onBack && (
        <Button className={thumbClass} disabled={isHeld} onClick={onBack}>
          Back
        </Button>
      )}
      <div className="order-first basis-full text-xs text-ink-soft sm:order-none sm:mr-auto sm:basis-auto">{status}</div>
      <div className="ml-auto flex flex-wrap gap-2">{children}</div>
    </div>
  )
}
