import type { ReactNode } from 'react'
import { StatusPill } from '@/components/ui/StatusPill'
import { formatDateTime } from '@/lib/dates'
import type { Motion } from '../api/types'
import { motionTone, wordsOf } from '../model/words'
import { Card } from './parts'

const votes = ({ in_favour, against, abstained }: Motion['tally']) => `${in_favour} for, ${against} against, ${abstained} abstained`

/** One motion and its count. Another committee's motion says nothing about who took part. */
export function MotionCard({ motion, children }: Readonly<{ motion: Motion; children?: ReactNode }>) {
  return (
    <Card>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <h3 className="wrap-break-word text-sm font-semibold text-ink">{motion.title}</h3>
        <StatusPill label={wordsOf(motion.status)} tone={motionTone[motion.status]} />
      </div>
      {motion.body && <p className="whitespace-pre-line wrap-break-word text-sm text-ink">{motion.body}</p>}
      <p className="text-xs text-ink-soft">
        {wordsOf(motion.category)}. {wordsOf(motion.threshold)}. {votes(motion.tally)}.
        {motion.moved_by_name && ` Put forward by ${motion.moved_by_name}.`}
        {motion.finalized_at && ` Closed ${formatDateTime(motion.finalized_at)}${motion.finalized_by_name ? ` by ${motion.finalized_by_name}` : ''}.`}
      </p>
      {children}
    </Card>
  )
}
