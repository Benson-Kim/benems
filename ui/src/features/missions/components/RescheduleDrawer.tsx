import { useState } from 'react'
import { ConfirmActionDialog } from '@/components/records/ConfirmActionDialog'
import { Button } from '@/components/ui/Button'
import { RadioGroup } from '@/components/ui/Toggles'
import type { Mission, RescheduleInput } from '../api/types'
import { useActivities, useRetreatDays, useSessions } from '../hooks/queries'
import { useMissionMutations } from '../hooks/useMissionMutations'
import { confirmReschedule, isSameSchedule, movesOf, movesProblem, partsOf, timesIn, withTimes, type ScheduleDraft, type SchedulePart, type Times } from '../model/schedule'
import { MAX_SHIFT_DAYS, shiftProblem } from '../model/validation'
import { FormDrawer } from './FormDrawer'
import { CountField, DateInput, LoadFailure, LoadMore, TimeInput } from './parts'

const MODES = ['SHIFT', 'PARTS'] as const
type Mode = (typeof MODES)[number]
const MODE_LABELS: Record<Mode, string> = { SHIFT: 'Move everything by a number of days', PARTS: 'Change the dates of single parts' }
const DIRECTIONS = ['LATER', 'EARLIER'] as const
type Direction = (typeof DIRECTIONS)[number]

const LABELS = {
  EVENT: ['First day', 'Last day'],
  RETREAT_DAY: ['Date', null],
  RETREAT_SESSION: ['Starts', 'Ends'],
} as const

function PartFields({ part, times, onChange }: Readonly<{ part: SchedulePart; times: Times; onChange: (change: Partial<Times>) => void }>) {
  const [first, last] = LABELS[part.kind]
  const Input = part.kind === 'RETREAT_SESSION' ? TimeInput : DateInput
  return (
    <fieldset className="space-y-2 border-t border-line pt-4 first:border-t-0 first:pt-0">
      <legend className="text-sm font-medium text-ink">{part.name}</legend>
      <div className="grid gap-4 sm:grid-cols-2">
        <Input label={first} value={times.from} onChange={(from) => onChange({ from })} />
        {last && <Input label={last} value={times.until} onChange={(until) => onChange({ until })} />}
      </div>
    </fieldset>
  )
}

interface Props {
  trip: Mission
  onClose: () => void
  onMoved: (saved: Mission) => void
}

export function RescheduleDrawer({ trip, onClose, onMoved }: Readonly<Props>) {
  const { form, reschedule } = useMissionMutations()
  const activities = useActivities(trip.id)
  const retreat = useRetreatDays(trip.plan?.retreat_id ?? null)
  const sessions = useSessions(retreat.days.map((day) => day.id))
  const [mode, setMode] = useState<Mode>('SHIFT')
  const [direction, setDirection] = useState<Direction>('LATER')
  const [days, setDays] = useState<number | null>(null)
  const [draft, setDraft] = useState<ScheduleDraft>({})
  // The programme as it was when the person began. Every version sent comes from here, never from a later reading.
  const [seen, setSeen] = useState<{ trip: Mission; parts: SchedulePart[] } | null>(null)
  const [asking, setAsking] = useState<RescheduleInput | null>(null)

  const latest = partsOf(trip, activities.rows, retreat.days, sessions.sessions)
  const hasRetreat = trip.plan?.retreat_id != null
  const isLoading = activities.list.isPending || (hasRetreat && (retreat.query.isPending || sessions.isPending))
  const isBroken = activities.list.isError || retreat.query.isError || sessions.isError
  const isReading = activities.list.isFetching || retreat.query.isFetching || sessions.isFetching
  const isWhole = !isLoading && !isBroken && !activities.list.hasNextPage
  if (!seen && isWhole && !isReading) setSeen({ trip, parts: latest })
  const isOutdated = seen !== null && isWhole && !isReading && (seen.trip.version !== trip.version || !isSameSchedule(seen.parts, latest))
  const parts = seen?.parts ?? []

  const readAgain = () => {
    form.clear()
    setDraft({})
    setSeen(null)
  }
  const retry = () => {
    void activities.list.refetch()
    if (hasRetreat) void retreat.query.refetch()
    sessions.refetch()
  }

  const submit = () => {
    if (isOutdated) return readAgain()
    const shift = days === null ? null : direction === 'LATER' ? days : -days
    const problem = mode === 'SHIFT' ? shiftProblem(shift) : movesProblem(parts, draft)
    if (problem) return form.refuse(problem)
    form.clear()
    setAsking(mode === 'SHIFT' ? { shift_days: shift ?? 0 } : { changes: movesOf(parts, draft) })
  }

  return (
    <>
      <FormDrawer
        title="Reschedule"
        subtitle={trip.title}
        width="max-w-lg"
        submitLabel={isOutdated ? 'Read the latest programme' : 'Continue'}
        form={form}
        isReady={seen !== null}
        onSubmit={submit}
        onClose={onClose}
      >
        {isBroken && <LoadFailure message="The programme could not be loaded. Try again shortly." retry={retry} busy={isReading} />}
        {!isBroken && !seen && activities.list.hasNextPage && (
          <>
            <p className="text-sm text-ink-soft">This trip has more activities than fit in one reading. Load all of them first.</p>
            <LoadMore list={activities.list} what="activities" />
          </>
        )}
        {!isBroken && !seen && !activities.list.hasNextPage && <p className="text-sm text-ink-soft">Loading the programme…</p>}
        {isOutdated && (
          <p role="alert" className="rounded-lg bg-warning/10 px-3 py-2 text-sm text-ink">
            The programme changed while you had it open, so nothing can be moved from here. Read the latest programme and choose the dates again.
          </p>
        )}
        {seen && !isOutdated && (
          <>
            <RadioGroup name="reschedule-mode" legend="What moves" options={MODES} optionLabel={(option) => MODE_LABELS[option]} value={mode} onChange={setMode} />
            {mode === 'SHIFT' ? (
              <>
                <CountField label={`Days, up to ${MAX_SHIFT_DAYS}`} value={days} onChange={setDays} />
                <RadioGroup
                  name="reschedule-direction"
                  legend="Direction"
                  options={DIRECTIONS}
                  optionLabel={(option) => (option === 'LATER' ? 'Later' : 'Earlier')}
                  value={direction}
                  onChange={setDirection}
                />
              </>
            ) : (
              <>
                {parts.map((part) => (
                  <PartFields
                    key={part.id}
                    part={part}
                    times={timesIn(draft, part)}
                    onChange={(change) => setDraft((current) => withTimes(parts, current, part, change))}
                  />
                ))}
                {Object.keys(draft).length > 0 && (
                  <Button size="sm" onClick={() => setDraft({})}>
                    Undo my changes
                  </Button>
                )}
              </>
            )}
          </>
        )}
      </FormDrawer>
      <ConfirmActionDialog
        asking={asking && seen && confirmReschedule(seen.trip, asking)}
        form={form}
        onConfirm={() => asking && seen && reschedule(seen.trip, asking, onMoved)}
        onClose={() => setAsking(null)}
      />
    </>
  )
}
