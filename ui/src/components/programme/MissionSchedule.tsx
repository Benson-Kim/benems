import { useState, type InputHTMLAttributes, type ReactNode } from 'react'
import { Modal, ModalButton } from '@/components/ui/Modal'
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

type Act = ReturnType<typeof useRecordAction>['act']

interface ScheduleProps {
  trip: MissionTrip
  act: Act
}

const approvalsGoStale = (trip: MissionTrip) =>
  `This starts plan revision ${trip.programmeRevision + 1}, so every plan approval has to be given again.`

function ActionModal({ title, confirmLabel, danger, onConfirm, onClose, children }: {
  title: string
  confirmLabel: string
  danger?: boolean
  onConfirm: () => Promise<unknown>
  onClose: () => void
  children: ReactNode
}) {
  const [pending, setPending] = useState(false)
  const confirm = async () => {
    setPending(true)
    try {
      await onConfirm()
    } finally {
      onClose()
    }
  }
  return (
    <Modal
      open
      onClose={onClose}
      title={title}
      footer={
        <>
          <ModalButton onClick={onClose}>Cancel</ModalButton>
          <ModalButton variant={danger ? 'danger' : 'primary'} disabled={pending} onClick={() => void confirm()}>
            {confirmLabel}
          </ModalButton>
        </>
      }
    >
      <div className="space-y-4">{children}</div>
    </Modal>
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

function MoveProgrammeModal({ trip, act, onClose }: ScheduleProps & { onClose: () => void }) {
  const [days, setDays] = useState('')
  const [later, setLater] = useState(true)
  const moveBy = Number(days) * (later ? 1 : -1)
  return (
    <ActionModal
      title="Move the whole programme"
      confirmLabel="Move programme"
      onClose={onClose}
      onConfirm={() =>
        act(
          () => shiftProgramme(trip.id, trip.version, moveBy),
          `The programme moved ${Math.abs(moveBy)} days ${later ? 'later' : 'earlier'}. Plan approvals need renewing.`,
        )
      }
    >
      <Input label="Days" inputMode="numeric" value={days} onChange={(e) => setDays(e.target.value)} />
      <label className={`block ${labelClass}`}>
        Direction
        <select className={`mt-1.5 ${inputClass}`} value={later ? 'later' : 'earlier'} onChange={(e) => setLater(e.target.value === 'later')}>
          <option value="later">Later</option>
          <option value="earlier">Earlier</option>
        </select>
      </label>
      <Consequence>
        Arrival, departure, open school visits, activities and retreat days move together. Completed and cancelled items stay where
        they are. {approvalsGoStale(trip)}
      </Consequence>
    </ActionModal>
  )
}

function RescheduleVisitModal({ trip, act, visit, onClose }: ScheduleProps & { visit: SchoolVisit; onClose: () => void }) {
  const [date, setDate] = useState(visit.date ?? '')
  return (
    <ActionModal
      title={`Reschedule the visit to ${visit.schoolName}`}
      confirmLabel="Reschedule visit"
      onClose={onClose}
      onConfirm={() =>
        act(() => rescheduleVisit(trip.id, trip.version, visit.id, date), `The visit to ${visit.schoolName} is rescheduled. Plan approvals need renewing.`)
      }
    >
      <Input label="New date" type="date" value={date} onChange={(e) => setDate(e.target.value)} />
      <Consequence>{approvalsGoStale(trip)}</Consequence>
    </ActionModal>
  )
}

function CancelVisitModal({ trip, act, visit, onClose }: ScheduleProps & { visit: SchoolVisit; onClose: () => void }) {
  return (
    <ActionModal
      title={`Cancel the visit to ${visit.schoolName}?`}
      confirmLabel="Cancel visit"
      danger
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

export function SchoolVisitsTable({ trip, act, columns, readOnly }: ScheduleProps & { columns: Column<SchoolVisit>[]; readOnly: boolean }) {
  const [pending, setPending] = useState<VisitAction | null>(null)
  const actions: Column<SchoolVisit> = {
    header: 'Actions',
    align: 'right',
    accessor: (v) =>
      visitIsOpen(v) ? (
        <span className="flex justify-end gap-1">
          <RowAction label="Reschedule" onClick={() => setPending({ kind: 'reschedule', visit: v })} />
          <RowAction label="Cancel" danger onClick={() => setPending({ kind: 'cancel', visit: v })} />
        </span>
      ) : null,
  }
  const close = () => setPending(null)
  return (
    <>
      <Table columns={readOnly ? columns : [...columns, actions]} rows={trip.schoolVisits} rowKey={(v) => v.id} emptyMessage="No school visits planned yet." />
      {pending?.kind === 'reschedule' && <RescheduleVisitModal trip={trip} act={act} visit={pending.visit} onClose={close} />}
      {pending?.kind === 'cancel' && <CancelVisitModal trip={trip} act={act} visit={pending.visit} onClose={close} />}
    </>
  )
}

export function CreateRetreat({ trip, act }: ScheduleProps) {
  const [open, setOpen] = useState(false)
  const [firstDate, setFirstDate] = useState('')
  const [venue, setVenue] = useState(trip.venue)
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-line bg-surface p-5">
      <p className="text-sm text-ink-soft">This trip has no retreat yet.</p>
      <ModalButton variant="primary" onClick={() => setOpen(true)}>
        Create retreat
      </ModalButton>
      {open && (
        <ActionModal
          title="Create the three-day retreat"
          confirmLabel="Create retreat"
          onClose={() => setOpen(false)}
          onConfirm={() =>
            act(() => createRetreat(trip.id, trip.version, firstDate, venue), 'The retreat is created with days 1, 2 and 3. Add sessions to each day.')
          }
        >
          <Input label="First day" type="date" value={firstDate} onChange={(e) => setFirstDate(e.target.value)} />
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

const historyColumns: Column<ScheduleChange>[] = [
  { header: 'When', accessor: (c) => date(c.at.slice(0, 10)) },
  { header: 'Change', accessor: (c) => <span className="font-medium">{c.subject}</span> },
  { header: 'From', accessor: (c) => shown(c.from) },
  { header: 'To', accessor: (c) => shown(c.to) },
]

export function ScheduleTab({ trip, act, readOnly }: ScheduleProps & { readOnly: boolean }) {
  const [moving, setMoving] = useState(false)
  const history = [...(trip.scheduleHistory ?? [])].reverse()
  return (
    <div className="space-y-6">
      {!readOnly && programmeCanMove(trip) && (
        <div className="flex justify-end">
          <ModalButton onClick={() => setMoving(true)}>Move programme</ModalButton>
        </div>
      )}
      <Table columns={historyColumns} rows={history} rowKey={(c) => `${c.at}-${c.subject}`} emptyMessage="No date, base or cancellation changes yet." />
      <InfoPanel title="Schedule history">
        <p>Every change to a date or the base, and every cancellation, is kept here, newest first. Each one starts a new plan revision, so earlier approvals stop counting.</p>
      </InfoPanel>
      {moving && <MoveProgrammeModal trip={trip} act={act} onClose={() => setMoving(false)} />}
    </div>
  )
}
