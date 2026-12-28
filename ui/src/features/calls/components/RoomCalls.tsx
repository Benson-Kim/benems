import { useState } from 'react'
import { CalendarPlus, Phone } from 'lucide-react'
import { FormDrawer } from '@/components/records/FormDrawer'
import { LoadFailure, TextField } from '@/components/records/parts'
import { Button } from '@/components/ui/Button'
import { DateField } from '@/components/ui/DateField'
import { TimeField } from '@/components/ui/TimeField'
import { Checkbox, RadioGroup } from '@/components/ui/Toggles'
import { RoomDonorNotice, type Room } from '@/features/chat'
import { buttonClass } from '@/lib/buttonStyles'
import { addDays, formatDateTime, orgTodayIso } from '@/lib/dates'
import { errorText } from '@/lib/errors'
import { can } from '@/lib/permissions'
import { useSignedInUser } from '@/lib/session'
import { useOpenCall, useRoomCalls } from '../hooks/useCalls'
import { callAddress } from '../model/address'
import { choosesKind, DAYS_AHEAD, isOpen, LONGEST_TOPIC, plannedTime } from '../model/meetings'
import { callName, MEETING_KINDS } from '../model/words'

const COMMITTEE_KINDS = ['committee_meeting', 'board_governance'] as const

function CallDrawer({ room, isForLater, onClose }: Readonly<{ room: Room; isForLater: boolean; onClose: () => void }>) {
  const { form, open } = useOpenCall()
  const [topic, setTopic] = useState('')
  const [date, setDate] = useState('')
  const [time, setTime] = useState('')
  const [waitingRoom, setWaitingRoom] = useState(false)
  const [kind, setKind] = useState<(typeof COMMITTEE_KINDS)[number]>('committee_meeting')
  const [isRecorded, setIsRecorded] = useState(false)
  const recorded = kind === 'board_governance' && isRecorded
  const today = orgTodayIso()

  const submit = () => {
    if (isForLater && (!date || !time)) {
      form.refuse('Choose a day and a time.')
      return
    }
    open(
      {
        room_id: room.id,
        topic: topic.trim(),
        waiting_room: waitingRoom,
        recorded,
        ...(choosesKind(room.kind) ? { kind } : {}),
        ...(isForLater ? { scheduled_for: plannedTime(date, time) } : {}),
      },
      // A call needs a page of its own: only that one may use the microphone and camera
      (call) => (isForLater ? onClose() : window.location.assign(callAddress(call.id))),
    )
  }

  return (
    <FormDrawer
      title={isForLater ? 'Plan a call' : 'Start a call'}
      subtitle="Everyone in this conversation can join it."
      submitLabel={isForLater ? 'Plan the call' : 'Start the call'}
      form={form}
      onSubmit={submit}
      onClose={onClose}
    >
      <RoomDonorNotice room={room} />
      <TextField label="What it is about (optional)" value={topic} maxLength={LONGEST_TOPIC} onChange={setTopic} />
      <p className="text-xs text-ink-soft">KenyaHELP’s server can read this, so leave out names of beneficiaries.</p>
      {isForLater && (
        <div className="grid gap-4 sm:grid-cols-2">
          <DateField value={date} min={today} max={addDays(today, DAYS_AHEAD)} aria-label="Day" placeholder="Choose a day" onChange={setDate} />
          <TimeField value={time} aria-label="Time in Nairobi" onChange={setTime} />
        </div>
      )}
      {choosesKind(room.kind) && (
        <RadioGroup name="kind" legend="Kind of meeting" options={COMMITTEE_KINDS} optionLabel={(option) => MEETING_KINDS[option]} value={kind} onChange={setKind} />
      )}
      {kind === 'board_governance' && <Checkbox label="Record this meeting" checked={isRecorded} onChange={(e) => setIsRecorded(e.target.checked)} />}
      {recorded && (
        <p className="rounded-lg bg-warning/10 px-3 py-2 text-sm text-ink">
          A recorded meeting is not end-to-end encrypted. Two officers and everyone who joins must agree before anything is recorded.
        </p>
      )}
      <Checkbox label="Let each person in from a waiting room" checked={waitingRoom} onChange={(e) => setWaitingRoom(e.target.checked)} />
    </FormDrawer>
  )
}

/** The calls of a conversation, shown above its messages. */
export function RoomCalls({ room }: Readonly<{ room: Room }>) {
  const user = useSignedInUser()
  const calls = useRoomCalls(room.id)
  const [opening, setOpening] = useState<'now' | 'later' | null>(null)
  const canStart = can(user, 'call.start') && calls.data?.takes_calls === true
  const items = calls.data?.items ?? []
  const current = items.find((call) => isOpen(call.state))
  const planned = items.filter((call) => call.state === 'scheduled')
  if (!canStart && items.length === 0 && !calls.isError) return null

  return (
    <section aria-label="Calls" className="space-y-3 border-b border-line p-4">
      {calls.isError && <LoadFailure message={errorText(calls.error, 'The calls could not be loaded. Try again.')} retry={calls.refetch} busy={calls.isFetching} />}
      {current && (
        <div role="status" className="flex flex-wrap items-center justify-between gap-3 rounded-lg bg-success/10 px-3 py-2 text-sm text-ink">
          <span className="wrap-break-word min-w-0">
            <span className="font-semibold">{callName(current)}</span> is open now{current.is_recorded && ', and is a recorded meeting'}.
          </span>
          <a href={callAddress(current.id)} className={buttonClass('primary', 'sm')}>
            <Phone aria-hidden="true" /> Join
          </a>
        </div>
      )}
      {planned.length > 0 && (
        <ul aria-label="Planned calls" className="space-y-2">
          {planned.map((call) => (
            <li key={call.id} className="flex flex-wrap items-center justify-between gap-3 text-sm text-ink">
              <span className="wrap-break-word min-w-0">
                {callName(call)}, {formatDateTime(call.scheduled_for ?? '')}
              </span>
              <a href={callAddress(call.id)} aria-label={`Open ${callName(call)}`} className={buttonClass('secondary', 'sm')}>
                Open
              </a>
            </li>
          ))}
        </ul>
      )}
      {canStart && (
        <div className="flex flex-wrap gap-2">
          {!current && (
            <Button size="sm" onClick={() => setOpening('now')}>
              <Phone aria-hidden="true" /> Start a call
            </Button>
          )}
          <Button size="sm" onClick={() => setOpening('later')}>
            <CalendarPlus aria-hidden="true" /> Plan a call
          </Button>
        </div>
      )}
      {opening && <CallDrawer room={room} isForLater={opening === 'later'} onClose={() => setOpening(null)} />}
    </section>
  )
}
