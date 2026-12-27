import type { ReactNode } from 'react'
import { StatusPill } from '@/components/ui/StatusPill'
import type { SchoolWindow } from '../api/types'
import { timesOf } from '../model/calendar'
import { windowTone, wordsOf } from '../model/words'
import { Card } from './parts'

export function VisitCard({ visit, children }: Readonly<{ visit: SchoolWindow; children?: ReactNode }>) {
  return (
    <Card>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <h3 className="wrap-break-word text-sm font-semibold text-ink">{visit.title}</h3>
        <StatusPill label={wordsOf(visit.state)} tone={windowTone[visit.state]} />
      </div>
      <p className="text-xs text-ink-soft">{timesOf(visit)}</p>
      {visit.note && <p className="whitespace-pre-line wrap-break-word text-sm text-ink">{visit.note}</p>}
      {children}
    </Card>
  )
}
