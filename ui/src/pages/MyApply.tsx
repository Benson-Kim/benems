import { useState, type FormEvent, type ReactNode } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Table, type Column } from '@/components/ui/Table'
import { ModalButton } from '@/components/ui/Modal'
import { SidePanel } from '@/components/ui/SidePanel'
import { StatusPill } from '@/components/ui/StatusPill'
import { usePagedRows } from '@/components/ui/usePagedRows'
import { PreviewAs } from '@/components/portal/PreviewAs'
import { inputClass, labelClass } from '@/lib/formStyles'
import { formatDate } from '@/lib/dates'
import { UserFacingError } from '@/lib/errors'
import { ConflictError } from '@/lib/mockStore'
import { portalGraduates } from '@/lib/portal'
import {
  changeApplication,
  changeProblem,
  cyclesOpenTo,
  maxChangeNote,
  maxCourse,
  myApplications,
  newApplicationProblem,
  sendApplication,
  startApplication,
  type PortalApplication,
} from '@/lib/myScholarships'

const scholarshipQueries = ['my-scholarships', 'my-award-history', 'scholarship-applications', 'scholarship-summary']

const failure = (err: unknown) => {
  if (err instanceof ConflictError) return 'This application changed while you had it open, so nothing was saved. Close it and open it again.'
  if (err instanceof UserFacingError) return err.message
  return 'Your application could not be saved. Try again.'
}

function useApplicationSave(run: () => Promise<PortalApplication>, onDone: () => void) {
  const queryClient = useQueryClient()
  const [error, setError] = useState<string | null>(null)
  const save = useMutation({
    mutationFn: run,
    onSuccess: () => {
      for (const key of scholarshipQueries) void queryClient.invalidateQueries({ queryKey: [key] })
      onDone()
    },
    onError: (err) => setError(failure(err)),
  })
  const attempt = (problem: string | null) => {
    setError(problem)
    if (!problem) save.mutate()
  }
  return { error, attempt, pending: save.isPending }
}

function ApplicationPanel(props: {
  title: string
  subtitle: string
  action: string
  pending: boolean
  error: string | null
  onSubmit: () => void
  onClose: () => void
  children: ReactNode
}) {
  const submit = (e: FormEvent) => {
    e.preventDefault()
    props.onSubmit()
  }
  return (
    <SidePanel
      open
      onClose={props.onClose}
      title={props.title}
      subtitle={props.subtitle}
      footer={
        <>
          <ModalButton type="button" onClick={props.onClose}>
            Close
          </ModalButton>
          <ModalButton type="submit" form="application-form" variant="primary" disabled={props.pending}>
            {props.action}
          </ModalButton>
        </>
      }
    >
      <form id="application-form" noValidate onSubmit={submit} className="space-y-4">
        {props.error && (
          <p role="alert" className="rounded-lg bg-danger/10 px-3 py-2 text-sm text-danger">
            {props.error}
          </p>
        )}
        {props.children}
      </form>
    </SidePanel>
  )
}

function CourseField({ value, onChange, autoFocus }: { value: string; onChange: (value: string) => void; autoFocus?: boolean }) {
  return (
    <label className="block space-y-1.5">
      <span className={labelClass}>Course and college or university</span>
      <input
        className={inputClass}
        value={value}
        maxLength={maxCourse}
        placeholder="For example, BSc Nursing, Moi University"
        onChange={(e) => onChange(e.target.value)}
        autoFocus={autoFocus}
      />
    </label>
  )
}

function StartPanel({ graduateId, onClose }: { graduateId: string; onClose: () => void }) {
  const [cycles] = useState(() => cyclesOpenTo(graduateId))
  const [cycle, setCycle] = useState<string>(cycles[0] ?? '')
  const [course, setCourse] = useState('')
  const input = { cycle, course }
  const { error, attempt, pending } = useApplicationSave(() => startApplication(graduateId, input), onClose)

  return (
    <ApplicationPanel
      title="Start an application"
      subtitle="It is saved as a draft. You can change it until you send it."
      action="Save as draft"
      pending={pending}
      error={error}
      onSubmit={() => attempt(newApplicationProblem(input))}
      onClose={onClose}
    >
      <label className="block space-y-1.5">
        <span className={labelClass}>Scholarship cycle</span>
        <select className={inputClass} value={cycle} onChange={(e) => setCycle(e.target.value)}>
          {cycles.map((c) => (
            <option key={c} value={c}>
              {c}
            </option>
          ))}
        </select>
      </label>
      <CourseField value={course} onChange={setCourse} autoFocus />
    </ApplicationPanel>
  )
}

function ChangePanel({ graduateId, application, onClose }: { graduateId: string; application: PortalApplication; onClose: () => void }) {
  const [course, setCourse] = useState(application.course)
  const [note, setNote] = useState('')
  const input = { course, note }
  const { error, attempt, pending } = useApplicationSave(
    () => changeApplication(graduateId, application.id, application.version, input),
    onClose,
  )

  return (
    <ApplicationPanel
      title="Change your application"
      subtitle={`${application.cycle}, ${application.status.label}`}
      action="Save changes"
      pending={pending}
      error={error}
      onSubmit={() => attempt(changeProblem(input))}
      onClose={onClose}
    >
      <CourseField value={course} onChange={setCourse} />
      <label className="block space-y-1.5">
        <span className={labelClass}>What did you change?</span>
        <textarea className={inputClass} rows={3} maxLength={maxChangeNote} value={note} onChange={(e) => setNote(e.target.value)} autoFocus />
      </label>
      <p className="text-sm text-ink-soft">Each change is kept as a new revision. KenyaHELP sees it when you send the application.</p>
    </ApplicationPanel>
  )
}

function SendPanel({ graduateId, application, onClose }: { graduateId: string; application: PortalApplication; onClose: () => void }) {
  const { error, attempt, pending } = useApplicationSave(() => sendApplication(graduateId, application.id, application.version), onClose)

  return (
    <ApplicationPanel
      title="Send your application"
      subtitle={application.cycle}
      action="Send to KenyaHELP"
      pending={pending}
      error={error}
      onSubmit={() => attempt(null)}
      onClose={onClose}
    >
      <dl className="space-y-3 text-sm">
        <div>
          <dt className={labelClass}>Course and college or university</dt>
          <dd className="text-ink">{application.course}</dd>
        </div>
      </dl>
      <p className="text-sm text-ink-soft">
        Once you send it, KenyaHELP reviews it. You cannot change it here unless KenyaHELP asks you for more information.
      </p>
    </ApplicationPanel>
  )
}

type Opened = { kind: 'start' } | { kind: 'change' | 'send'; application: PortalApplication }

export function MyApply() {
  const [graduates] = useState(portalGraduates)
  const [graduateId, setGraduateId] = useState(() => graduates[0]?.id ?? '')
  const [opened, setOpened] = useState<Opened | null>(null)
  const { data = [], isPending, isError } = useQuery({ queryKey: ['my-scholarships', graduateId], queryFn: () => myApplications(graduateId) })
  const paged = usePagedRows(data, 'applications')
  const canStart = !isPending && !!graduateId && cyclesOpenTo(graduateId).length > 0
  const close = () => setOpened(null)

  const columns: Column<PortalApplication>[] = [
    { header: 'Cycle', accessor: (a) => a.cycle },
    { header: 'Course', accessor: (a) => a.course },
    { header: 'Sent', accessor: (a) => (a.sentOn ? formatDate(a.sentOn) : 'Not sent') },
    { header: 'Status', accessor: (a) => <StatusPill label={a.status.label} tone={a.status.tone} /> },
    {
      header: '',
      align: 'right',
      accessor: (a) =>
        a.withGraduate && (
          <span className="inline-flex gap-2">
            <ModalButton type="button" onClick={() => setOpened({ kind: 'change', application: a })}>
              Change
            </ModalButton>
            <ModalButton type="button" variant="primary" onClick={() => setOpened({ kind: 'send', application: a })}>
              Send
            </ModalButton>
          </span>
        ),
    },
  ]

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-ink">Apply for a scholarship</h1>
          <p className="text-sm text-ink-soft">
            Start a PSS application. It is kept as a draft you can change until you send it to KenyaHELP.
          </p>
        </div>
        <div className="flex flex-wrap items-end gap-3">
          <PreviewAs
            graduates={graduates}
            value={graduateId}
            onChange={(id) => {
              setGraduateId(id)
              close()
              paged.firstPage()
            }}
          />
          <ModalButton type="button" variant="primary" onClick={() => setOpened({ kind: 'start' })} disabled={!canStart}>
            Start an application
          </ModalButton>
        </div>
      </div>
      {!isPending && !canStart && graduateId && (
        <p className="text-sm text-ink-soft">There is no open scholarship cycle you have not applied to yet.</p>
      )}
      {isError ? (
        <p className="text-sm text-danger">Your applications could not be loaded. Try again shortly.</p>
      ) : (
        <div className="space-y-4">
          <Table columns={columns} rows={paged.rows} rowKey={(a) => a.id} loading={isPending} emptyMessage="You have not started an application yet." />
          {paged.pagination}
        </div>
      )}
      {opened?.kind === 'start' && <StartPanel key={graduateId} graduateId={graduateId} onClose={close} />}
      {opened?.kind === 'change' && <ChangePanel key={opened.application.id} graduateId={graduateId} application={opened.application} onClose={close} />}
      {opened?.kind === 'send' && <SendPanel key={opened.application.id} graduateId={graduateId} application={opened.application} onClose={close} />}
    </div>
  )
}
