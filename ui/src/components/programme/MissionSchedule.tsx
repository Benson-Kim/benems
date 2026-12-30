import { useEffect, useId, useMemo, useRef, useState, type InputHTMLAttributes, type ReactNode } from 'react'
import { Modal } from '@/components/ui/Modal'
import { RowAction } from '@/components/ui/RecordActions'
import { Table, type Column } from '@/components/ui/Table'
import { InfoPanel } from '@/components/ui/InfoPanel'
import type { useRecordAction } from '@/components/ui/useRecordAction'
import { inputClass, labelClass } from '@/lib/formStyles'
import { formatDate } from '@/lib/dates'
import { cancelVisit, createRetreat, label, programmeCanMove, rescheduleVisit, shiftProgramme, visitIsOpen } from '@/lib/missions'
import type { StoredMission as MissionTrip } from '@/lib/eventStore'
import type { ScheduleChange, SchoolVisit } from '@/lib/missionTypes'
import { date, unknown } from './cells'
import { Button } from '@/components/ui/Button'
import { formatCount } from '@/lib/masks'
import { RadioGroup } from '@/components/ui/Toggles'

const directions = ['later', 'earlier'] as const
import { DateField } from '@/components/ui/DateField'

type Act = ReturnType<typeof useRecordAction>['act']

interface ScheduleProps {
  trip: MissionTrip
  act: Act
  busy?: boolean
}

const approvalsGoStale = (trip: MissionTrip) =>
  `This starts plan revision ${trip.programmeRevision + 1}, so every plan approval has to be given again.`

function ActionModal({ title, confirmLabel, danger, disabled, onConfirm, onClose, children }: {
  title: string
  confirmLabel: string
  danger?: boolean
  disabled?: boolean
  onConfirm: () => Promise<unknown>
  onClose: () => void
  children: ReactNode
}) {
  const [pending, setPending] = useState(false)
  const pendingRef = useRef(false)
  const mountedRef = useRef(true)
  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
    }
  }, [])
  const safeClose = () => {
    if (!pendingRef.current) onClose()
  }
  const confirm = async () => {
    if (pendingRef.current || disabled) return
    pendingRef.current = true
    setPending(true)
    try {
      const ok = await onConfirm()
      if (ok !== false && mountedRef.current) onClose()
    } finally {
      pendingRef.current = false
      if (mountedRef.current) setPending(false)
    }
  }
  return (
    <Modal
      open
      onClose={safeClose}
      title={title}
      footer={
        <>
          <Button type="button" disabled={pending} onClick={safeClose}>Cancel</Button>
          <Button type="button" variant={danger ? 'danger' : 'primary'} disabled={pending || disabled} onClick={() => void confirm()}>
            {confirmLabel}
          </Button>
        </>
      }
    >
      <div className="space-y-4">{children}</div>
    </Modal>
  )
}

function LabelledDate({ label: text, ...field }: Readonly<{ label: string; value: string; onChange: (iso: string) => void; onHeld: (isHeld: boolean) => void }>) {
  return (
    <div>
      <span className={`block ${labelClass}`}>{text}</span>
      <div className="mt-1.5">
        <DateField aria-label={text} {...field} />
      </div>
    </div>
  )
}

function Input({ label: text, ...props }: { label: string } & InputHTMLAttributes<HTMLInputElement>) {
  return (
    <label className={`block ${labelClass}`}>
      {text}
      <input className={`mt-1.5 ${inputClass}`} {...props} />
    </label>
  )
}

const Consequence = ({ children }: { children: ReactNode }) => <p className="text-sm text-ink-soft">{children}</p>

function MoveProgrammeModal({ trip, act, busy = false, onClose }: ScheduleProps & { onClose: () => void }) {
  const errorId = useId()
  const [days, setDays] = useState('')
  const [later, setLater] = useState(true)
  const dayCount = Number(days)
  const tooManyDays = days.length > 0 && dayCount > 365
  const moveBy = dayCount * (later ? 1 : -1)
  return (
    <ActionModal
      title="Move the whole programme"
      confirmLabel="Move programme"
      disabled={busy || !days || dayCount <= 0 || tooManyDays}
      onClose={onClose}
      onConfirm={() =>
        act(
          () => shiftProgramme(trip.id, trip.version, moveBy),
          `The programme moved ${Math.abs(moveBy)} ${dayCount === 1 ? 'day' : 'days'} ${later ? 'later' : 'earlier'}. Plan approvals need renewing.`,
        )
      }
    >
      <div>
        <Input
          label="Days"
          type="text"
          inputMode="numeric"
          autoComplete="off"
          maxLength={3}
          aria-invalid={tooManyDays || undefined}
          aria-describedby={tooManyDays ? errorId : undefined}
          value={days}
          onChange={(e) => setDays(formatCount(e.target.value))}
          className={`mt-1.5 ${inputClass} tabular-nums`}
        />
        {tooManyDays && <p id={errorId} role="alert" className="mt-1 text-xs text-danger">Move the programme by at most 365 days at a time.</p>}
      </div>
      <RadioGroup
        name="direction"
        legend="Direction"
        options={directions}
        optionLabel={(d) => (d === 'later' ? 'Later' : 'Earlier')}
        value={later ? 'later' : 'earlier'}
        onChange={(d) => setLater(d === 'later')}
      />
      <Consequence>
        Arrival, departure, open school visits, activities and retreat days move together. Completed and cancelled items stay where
        they are. {approvalsGoStale(trip)}
      </Consequence>
    </ActionModal>
  )
}

function RescheduleVisitModal({ trip, act, busy = false, visit, onClose }: ScheduleProps & { visit: SchoolVisit; onClose: () => void }) {
  const [date, setDate] = useState(visit.date ?? '')
  const [isDateHeld, setIsDateHeld] = useState(false)
  return (
    <ActionModal
      title={`Reschedule the visit to ${visit.schoolName}`}
      confirmLabel="Reschedule visit"
      disabled={busy || isDateHeld || !date || date === visit.date}
      onClose={onClose}
      onConfirm={() =>
        act(() => rescheduleVisit(trip.id, trip.version, visit.id, date), `The visit to ${visit.schoolName} is rescheduled. Plan approvals need renewing.`)
      }
    >
      <LabelledDate label="New date" value={date} onChange={setDate} onHeld={setIsDateHeld} />
      <Consequence>{approvalsGoStale(trip)}</Consequence>
    </ActionModal>
  )
}

function CancelVisitModal({ trip, act, busy = false, visit, onClose }: ScheduleProps & { visit: SchoolVisit; onClose: () => void }) {
  return (
    <ActionModal
      title={`Cancel the visit to ${visit.schoolName}?`}
      confirmLabel="Cancel visit"
      danger
      disabled={busy}
      onClose={onClose}
      onConfirm={() =>
        act(() => cancelVisit(trip.id, trip.version, visit.id), `The visit to ${visit.schoolName} is cancelled. Plan approvals need renewing.`)
      }
    >
      <Consequence>
        A cancelled visit cannot be reopened or rescheduled; plan a new visit instead. The cancellation is kept in the schedule history.{' '}
        {approvalsGoStale(trip)}
      </Consequence>
    </ActionModal>
  )
}

type VisitAction = { kind: 'reschedule' | 'cancel'; visit: SchoolVisit }

export function SchoolVisitsTable({ trip, act, busy = false, columns, readOnly }: ScheduleProps & { columns: Column<SchoolVisit>[]; readOnly: boolean }) {
  const [pending, setPending] = useState<VisitAction | null>(null)
  const actions: Column<SchoolVisit> = {
    header: 'Actions',
    align: 'right',
    accessor: (v) =>
      visitIsOpen(v) ? (
        <span className="flex justify-end gap-1">
          <RowAction label="Reschedule" disabled={busy} onClick={() => setPending({ kind: 'reschedule', visit: v })} />
          <RowAction label="Cancel" danger disabled={busy} onClick={() => setPending({ kind: 'cancel', visit: v })} />
        </span>
      ) : null,
  }
  const close = () => setPending(null)
  return (
    <>
      <Table columns={readOnly ? columns : [...columns, actions]} rows={trip.schoolVisits} rowKey={(v) => v.id} emptyMessage="No school visits planned yet." />
      {pending?.kind === 'reschedule' && <RescheduleVisitModal key={pending.visit.id} trip={trip} act={act} busy={busy} visit={pending.visit} onClose={close} />}
      {pending?.kind === 'cancel' && <CancelVisitModal trip={trip} act={act} busy={busy} visit={pending.visit} onClose={close} />}
    </>
  )
}

export function CreateRetreat({ trip, act, busy = false }: ScheduleProps) {
  const [open, setOpen] = useState(false)
  const [firstDate, setFirstDate] = useState('')
  const [isDateHeld, setIsDateHeld] = useState(false)
  const [venue, setVenue] = useState(trip.venue)
  const openModal = () => {
    setFirstDate('')
    setVenue(trip.venue)
    setOpen(true)
  }
  const closeModal = () => {
    setOpen(false)
    setFirstDate('')
    setVenue(trip.venue)
  }
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-line bg-surface p-4">
      <p className="text-sm text-ink-soft">This trip has no retreat yet.</p>
      <Button type="button" variant="primary" disabled={busy} onClick={openModal}>
        Create retreat
      </Button>
      {open && (
        <ActionModal
          title="Create the three-day retreat"
          confirmLabel="Create retreat"
          disabled={busy || isDateHeld || !firstDate || !venue.trim()}
          onClose={closeModal}
          onConfirm={() =>
            act(() => createRetreat(trip.id, trip.version, firstDate, venue.trim()), 'The retreat is created with days 1, 2 and 3. Add sessions to each day.')
          }
        >
          <LabelledDate label="First day" value={firstDate} onChange={setFirstDate} onHeld={setIsDateHeld} />
          <Input label="Venue" value={venue} onChange={(e) => setVenue(e.target.value)} />
          <Consequence>
            Days 1, 2 and 3 fall on consecutive dates inside the trip. Each day needs sessions before the trip can be confirmed. A retreat
            cannot be removed once created. {approvalsGoStale(trip)}
          </Consequence>
        </ActionModal>
      )}
    </div>
  )
}

const shown = (value: string | null) =>
  value === null ? unknown('—') : /^[A-Z_]+$/.test(value) ? label(value) : value.replace(/\d{4}-\d{2}-\d{2}/g, (iso) => formatDate(iso))

/** A From or To value to sort by: a code by its label, anything else (ISO dates included) as stored */
const sortText = (value: string | null) => (value && /^[A-Z_]+$/.test(value) ? label(value) : value)

const historyColumns: Column<ScheduleChange>[] = [
  { header: 'When', accessor: (c) => date(c.at.slice(0, 10)), sortValue: (c) => c.at },
  { header: 'Change', accessor: (c) => <span className="font-medium">{c.subject}</span>, sortValue: (c) => c.subject },
  { header: 'From', accessor: (c) => shown(c.from), sortValue: (c) => sortText(c.from) },
  { header: 'To', accessor: (c) => shown(c.to), sortValue: (c) => sortText(c.to) },
]

export function ScheduleTab({ trip, act, busy = false, readOnly }: ScheduleProps & { readOnly: boolean }) {
  const [moving, setMoving] = useState(false)
  const history = useMemo(
    () => [...(trip.scheduleHistory ?? [])].reverse(),
    [trip.scheduleHistory],
  )
  return (
    <div className="space-y-6">
      {!readOnly && programmeCanMove(trip) && (
        <div className="flex justify-end">
          <Button disabled={busy} onClick={() => setMoving(true)}>Move programme</Button>
        </div>
      )}
      <Table columns={historyColumns} rows={history} rowKey={(c) => `${c.at}-${c.subject}-${c.from ?? ''}-${c.to ?? ''}`} emptyMessage="No date, base or cancellation changes yet." />
      <InfoPanel title="Schedule history">
        <p>Every change to a date or the base, and every cancellation, is kept here, newest first. Each one starts a new plan revision, so earlier approvals stop counting.</p>
      </InfoPanel>
      {moving && <MoveProgrammeModal trip={trip} act={act} busy={busy} onClose={() => setMoving(false)} />}
    </div>
  )
}
