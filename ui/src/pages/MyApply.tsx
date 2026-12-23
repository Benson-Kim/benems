import { useEffect, useId, useRef, useState, type SubmitEvent, type ReactNode } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Table, type Column } from '@/components/ui/Table'
import { SidePanel } from '@/components/ui/SidePanel'
import { StatusPill } from '@/components/ui/StatusPill'
import { usePagedRows } from '@/components/ui/usePagedRows'
import { PreviewAs } from '@/components/portal/PreviewAs'
import { inputClass, labelClass } from '@/lib/formStyles'
import { formatDate } from '@/lib/dates'
import { UserFacingError } from '@/lib/errors'
import { ConflictError } from '@/lib/mockStore'
import { can } from '@/lib/permissions'
import { noPortalGraduateMessage, portalWriteContext, useOwnGraduateId, usePortalGraduateState } from '@/lib/portal'
import { useSignedInUser } from '@/lib/session'
import {
  applicationSaveError,
  changeApplication,
  changeProblem,
  maxChangeNote,
  fetchMyApplications,
  maxCourse,
  newApplicationProblem,
  openCyclesFor,
  sendApplication,
  startApplication,
  upsertPortalApplication,
  type PortalApplication,
} from '@/lib/myScholarships'
import type { ScholarshipCycle } from '@/lib/scholarships'
import { Button } from '@/components/ui/Button'
import { TextArea } from '@/components/ui/TextArea'
import { Select } from '@/components/ui/Select'

const secondaryScholarshipQueries = ['my-award-history', 'scholarship-applications', 'scholarship-summary', 'messages', 'dashboard-summary'] as const
const driftQueries = ['my-scholarships', 'scholarship-applications', 'scholarship-summary'] as const

function useApplicationSave(
  graduateId: string,
  run: () => Promise<PortalApplication>,
  onDone: () => void,
  options?: { lockOnServerRuleError?: boolean },
) {
  const queryClient = useQueryClient()
  const [error, setError] = useState<string | null>(null)
  const [locked, setLocked] = useState(false)
  const inFlightRef = useRef(false)
  const lockedRef = useRef(false)
  const onDoneRef = useRef(onDone)
  const lockOnServerRuleError = options?.lockOnServerRuleError ?? false
  useEffect(() => {
    onDoneRef.current = onDone
  }, [onDone])

  const save = useMutation({
    mutationFn: run,
    onMutate: () => graduateId,
    onSuccess: async (saved, _variables, targetGraduateId) => {
      const gid = targetGraduateId ?? graduateId
      if (gid) {
        queryClient.setQueryData<PortalApplication[]>(['my-scholarships', gid], (prev) => upsertPortalApplication(prev, saved))
      }
      for (const key of secondaryScholarshipQueries) {
        void queryClient.invalidateQueries({ queryKey: [key] })
      }
      await Promise.allSettled([
        queryClient.invalidateQueries({ queryKey: gid ? ['my-scholarships', gid] : ['my-scholarships'] }),
      ])
    },
    onError: (err) => {
      if (err instanceof ConflictError || err instanceof UserFacingError) {
        for (const key of driftQueries) {
          void queryClient.invalidateQueries({ queryKey: [key] })
        }
      }
    },
    onSettled: () => {
      inFlightRef.current = false
    },
  })

  const clearError = () => {
    if (!lockedRef.current && !locked) setError(null)
  }

  const attempt = (problem: string | null) => {
    if (inFlightRef.current || save.isPending || lockedRef.current || locked) return
    setError(problem)
    if (problem) return
    inFlightRef.current = true
    save.mutate(undefined, {
      onSuccess: () => {
        onDoneRef.current()
      },
      onError: (err) => {
        const isTerminal =
          err instanceof ConflictError || (lockOnServerRuleError && err instanceof UserFacingError && !err.retryable)
        if (isTerminal) {
          lockedRef.current = true
          setLocked(true)
        }
        setError(applicationSaveError(err))
      },
    })
  }

  return {
    error,
    clearError,
    locked,
    attempt,
    pending: save.isPending,
    isInFlight: () => inFlightRef.current || save.isPending,
  }
}

function ApplicationPanel(props: {
  title: string
  subtitle: string
  action: string
  pendingAction: string
  pending: boolean
  locked?: boolean
  isInFlight: () => boolean
  error: string | null
  errorId?: string
  onSubmit: () => void
  onClose: () => void
  children: ReactNode
}) {
  const formId = useId()
  const errorRef = useRef<HTMLParagraphElement>(null)
  useEffect(() => {
    if (props.error) errorRef.current?.scrollIntoView?.({ block: 'nearest' })
  }, [props.error])

  const safeClose = () => {
    if (!props.pending && !props.isInFlight()) props.onClose()
  }
  const submit = (e: SubmitEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (props.pending || props.locked || props.isInFlight()) return
    props.onSubmit()
  }
  const fieldsDisabled = props.pending || Boolean(props.locked)
  return (
    <SidePanel
      open
      onClose={safeClose}
      title={props.title}
      subtitle={props.subtitle}
      footer={
        <>
          <Button type="button" disabled={props.pending} onClick={safeClose}>
            Close
          </Button>
          <Button type="submit" form={formId} variant="primary" disabled={fieldsDisabled}>
            {props.pending ? props.pendingAction : props.action}
          </Button>
        </>
      }
    >
      <form id={formId} noValidate aria-busy={props.pending || undefined} onSubmit={submit} className="space-y-4">
        {props.error && (
          <p ref={errorRef} id={props.errorId} role="alert" className="rounded-lg bg-danger/10 px-3 py-2 text-sm text-danger">
            {props.error}
          </p>
        )}
        <fieldset disabled={fieldsDisabled} className="min-w-0 space-y-4">
          {props.children}
        </fieldset>
      </form>
    </SidePanel>
  )
}

function CourseField({
  value,
  onChange,
  autoFocus,
  invalid,
  describedBy,
}: {
  value: string
  onChange: (value: string) => void
  autoFocus?: boolean
  invalid?: boolean
  describedBy?: string
}) {
  return (
    <label className="block space-y-1.5">
      <span className={labelClass}>Course and college or university</span>
      <input
        className={inputClass}
        value={value}
        maxLength={maxCourse}
        placeholder="For example, BSc Nursing, Moi University"
        aria-invalid={invalid || undefined}
        aria-describedby={invalid ? describedBy : undefined}
        onChange={(e) => onChange(e.target.value)}
        autoFocus={autoFocus}
      />
    </label>
  )
}

function StartPanel({ graduateId, cycles, onClose }: { graduateId: string; cycles: readonly ScholarshipCycle[]; onClose: () => void }) {
  const errorId = useId()
  const [selectedCycle, setSelectedCycle] = useState<string>(() => cycles[0] ?? '')
  const [course, setCourse] = useState('')
  const resolvedCycle = cycles.includes(selectedCycle as ScholarshipCycle) ? selectedCycle : (cycles[0] ?? '')
  const { error, clearError, locked, attempt, pending, isInFlight } = useApplicationSave(
    graduateId,
    () => startApplication(graduateId, { cycle: resolvedCycle, course }),
    onClose,
  )
  const cycle = pending ? selectedCycle : resolvedCycle
  const displayedCycles =
    pending && selectedCycle && !cycles.includes(selectedCycle as ScholarshipCycle) ? [selectedCycle as ScholarshipCycle, ...cycles] : cycles
  const noOpenCycles = !pending && cycles.length === 0
  const input = { cycle, course }
  const courseInvalid = Boolean(error) && Boolean(cycle) && (!course.trim() || course.trim().length > maxCourse)

  return (
    <ApplicationPanel
      title="Start an application"
      subtitle="It is saved as a draft. You can change it until you send it."
      action="Save as draft"
      pendingAction="Saving…"
      pending={pending}
      locked={locked || noOpenCycles}
      isInFlight={isInFlight}
      error={error}
      errorId={errorId}
      onSubmit={() => {
        const problem = newApplicationProblem(input)
        if (!problem && selectedCycle !== cycle) setSelectedCycle(cycle)
        attempt(problem)
      }}
      onClose={onClose}
    >
      {noOpenCycles ? (
        <p className="text-sm text-ink-soft">There is no open scholarship cycle you have not applied to yet.</p>
      ) : (
        <>
          <label className="block space-y-1.5">
            <span className={labelClass}>Scholarship cycle</span>
            <Select
              value={cycle}
              disabled={pending || locked || noOpenCycles}
              onChange={(v) => {
                setSelectedCycle(v)
                clearError()
              }}
            >
              {displayedCycles.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </Select>
          </label>
          <CourseField
            value={course}
            invalid={courseInvalid}
            describedBy={errorId}
            onChange={(value) => {
              setCourse(value)
              clearError()
            }}
            autoFocus
          />
        </>
      )}
    </ApplicationPanel>
  )
}

function ChangePanel({ graduateId, application, onClose }: { graduateId: string; application: PortalApplication; onClose: () => void }) {
  const errorId = useId()
  const [course, setCourse] = useState(application.course)
  const [note, setNote] = useState('')
  const input = { course, note }
  const { error, clearError, locked, attempt, pending, isInFlight } = useApplicationSave(
    graduateId,
    () => changeApplication(graduateId, application.id, application.version, input),
    onClose,
    { lockOnServerRuleError: true },
  )
  const noteInvalid = Boolean(error) && (!note.trim() || note.trim().length > maxChangeNote)
  const courseInvalid = Boolean(error) && !noteInvalid && (!course.trim() || course.trim().length > maxCourse)

  return (
    <ApplicationPanel
      title="Change your application"
      subtitle={`${application.cycle}, ${application.status.label}`}
      action="Save changes"
      pendingAction="Saving…"
      pending={pending}
      locked={locked}
      isInFlight={isInFlight}
      error={error}
      errorId={errorId}
      onSubmit={() => attempt(changeProblem(input))}
      onClose={onClose}
    >
      <CourseField
        value={course}
        invalid={courseInvalid}
        describedBy={errorId}
        onChange={(value) => {
          setCourse(value)
          clearError()
        }}
      />
      <label className="block space-y-1.5">
        <span className={labelClass}>What did you change?</span>
        <TextArea
          rows={3}
          maxLength={maxChangeNote}
          value={note}
          aria-invalid={noteInvalid || undefined}
          aria-describedby={noteInvalid ? errorId : undefined}
          onChange={(e) => {
            setNote(e.target.value)
            clearError()
          }}
          autoFocus
        />
      </label>
      <p className="text-sm text-ink-soft">Each change is kept as a new revision. KenyaHELP sees it when you send the application.</p>
    </ApplicationPanel>
  )
}

function SendPanel({ graduateId, application, onClose }: { graduateId: string; application: PortalApplication; onClose: () => void }) {
  const { error, locked, attempt, pending, isInFlight } = useApplicationSave(
    graduateId,
    () => sendApplication(graduateId, application.id, application.version),
    onClose,
    { lockOnServerRuleError: true },
  )

  return (
    <ApplicationPanel
      title="Send your application"
      subtitle={application.cycle}
      action="Send to KenyaHELP"
      pendingAction="Sending…"
      pending={pending}
      locked={locked}
      isInFlight={isInFlight}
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

type Opened =
  | { kind: 'start'; graduateId: string }
  | { kind: 'change' | 'send'; graduateId: string; application: PortalApplication }

const emptyApplications: PortalApplication[] = []
const applicationDataColumns: Column<PortalApplication>[] = [
  { header: 'Cycle', accessor: (a) => a.cycle, sortValue: (a) => a.cycle },
  { header: 'Course', accessor: (a) => a.course, sortValue: (a) => a.course },
  { header: 'Sent', accessor: (a) => (a.sentOn ? formatDate(a.sentOn) : 'Not sent'), sortValue: (a) => a.sentOn },
  { header: 'Status', accessor: (a) => <StatusPill label={a.status.label} tone={a.status.tone} />, sortValue: (a) => a.status.label },
]

export function MyApply() {
  const { graduates, graduateId, setGraduateId, canPreview } = usePortalGraduateState()
  const user = useSignedInUser()
  const ownGraduateId = useOwnGraduateId(user.memberId)
  const canWrite =
    Boolean(graduateId) &&
    ownGraduateId === graduateId &&
    can(user, 'portal.application.manage', portalWriteContext(graduateId))
  const [opened, setOpened] = useState<Opened | null>(null)
  const [prevGraduateId, setPrevGraduateId] = useState(graduateId)

  const {
    data = emptyApplications,
    isLoading,
    isError,
    isFetching,
    refetch,
  } = useQuery({
    queryKey: ['my-scholarships', graduateId],
    queryFn: () => fetchMyApplications(graduateId),
    enabled: Boolean(graduateId),
  })
  const openCycles = openCyclesFor(data)
  const canStart = canWrite && !isLoading && !isError && openCycles.length > 0
  const close = () => setOpened(null)
  const activeOpened = canWrite && opened?.graduateId === graduateId ? opened : null

  const columns: Column<PortalApplication>[] = [
    ...applicationDataColumns,
    {
      header: '',
      align: 'right',
      accessor: (a) =>
        a.withGraduate && (
          <span className="inline-flex gap-2">
            <Button type="button" disabled={!canWrite} onClick={() => setOpened({ kind: 'change', graduateId, application: a })}>
              Change
            </Button>
            <Button type="button" variant="primary" disabled={!canWrite} onClick={() => setOpened({ kind: 'send', graduateId, application: a })}>
              Send
            </Button>
          </span>
        ),
    },
  ]
  const paged = usePagedRows(data, 'applications', columns)
  if (graduateId !== prevGraduateId) {
    setPrevGraduateId(graduateId)
    if (opened !== null) setOpened(null)
    paged.firstPage()
  }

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
          <Button type="button" variant="primary" onClick={() => setOpened({ kind: 'start', graduateId })} disabled={!canStart}>
            Start an application
          </Button>
        </div>
      </div>
      {graduateId && !canWrite && (
        <p className="text-sm text-ink-soft">You are previewing this portal. Only the graduate can start, change or send an application.</p>
      )}
      {!isLoading && !isError && canWrite && !canStart && (
        <p className="text-sm text-ink-soft">There is no open scholarship cycle you have not applied to yet.</p>
      )}
      {!graduateId ? (
        <p className="text-sm text-ink-soft">{noPortalGraduateMessage(canPreview)}</p>
      ) : isError ? (
        <div className="flex flex-wrap items-center gap-3">
          <p className="text-sm text-danger">Your applications could not be loaded. Try again shortly.</p>
          <Button type="button" size="sm" disabled={isFetching} onClick={() => void refetch()}>
            {isFetching ? 'Trying again…' : 'Try again'}
          </Button>
        </div>
      ) : (
        <div className="space-y-4">
          <Table columns={columns} rows={paged.rows} {...paged.sortProps} rowKey={(a) => a.id} loading={isLoading} emptyMessage="You have not started an application yet." />
          {paged.pagination}
        </div>
      )}
      {activeOpened?.kind === 'start' && <StartPanel key={graduateId} graduateId={graduateId} cycles={openCycles} onClose={close} />}
      {activeOpened?.kind === 'change' && (
        <ChangePanel key={`${graduateId}:${activeOpened.application.id}`} graduateId={graduateId} application={activeOpened.application} onClose={close} />
      )}
      {activeOpened?.kind === 'send' && (
        <SendPanel key={`${graduateId}:${activeOpened.application.id}`} graduateId={graduateId} application={activeOpened.application} onClose={close} />
      )}
    </div>
  )
}
