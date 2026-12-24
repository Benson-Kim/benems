import { useId, useRef, useState, type SubmitEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Table, type Column } from '@/components/ui/Table'
import { SidePanel } from '@/components/ui/SidePanel'
import { usePagedRows } from '@/components/ui/usePagedRows'
import { PreviewAs } from '@/components/portal/PreviewAs'
import { labelClass } from '@/lib/formStyles'
import { formatDate } from '@/lib/dates'
import { UserFacingError, errorText } from '@/lib/errors'
import { ConflictError } from '@/lib/mockStore'
import { useOwnGraduateId, usePortalGraduateState } from '@/lib/portal'
import { useSignedInUser } from '@/lib/session'
import { useKeyedIdempotency } from '@/lib/idempotency'
import { answerProblem, fetchSurveysFor, maxAnswer, scaleChoices, submitSurvey, type PortalSurvey } from '@/lib/surveys'
import { Button } from '@/components/ui/Button'
import { TextArea } from '@/components/ui/TextArea'
import { Select } from '@/components/ui/Select'

const failure = (err: unknown) => {
  if (err instanceof ConflictError) return 'This survey changed while you had it open, so nothing was sent. Close it and open it again.'
  return errorText(err, 'Your answers could not be sent. Try again.')
}

export function SurveyPanel({
  graduateId,
  survey,
  isOwn,
  onClose,
}: Readonly<{ graduateId: string; survey: PortalSurvey; isOwn: boolean; onClose: () => void }>) {
  const queryClient = useQueryClient()
  const formId = useId()
  const [answers, setAnswers] = useState<Record<string, string>>(() => ({ ...survey.answers }))
  const [error, setError] = useState<string | null>(null)
  const [locked, setLocked] = useState(false)
  const inFlightRef = useRef(false)
  const lockedRef = useRef(false)
  const readOnly = !isOwn || survey.collectedOn !== null
  const { sendOnce } = useKeyedIdempotency()
  const setAnswer = (id: string, value: string) => {
    if (!lockedRef.current && !locked) setError(null)
    setAnswers((a) => ({ ...a, [id]: value }))
  }
  const send = useMutation({
    mutationFn: () =>
      sendOnce([survey.id, survey.version, answers], (idempotencyKey) =>
        submitSurvey(graduateId, survey.id, survey.version, answers, { idempotencyKey }),
      ),
    onSuccess: async () => {
      await Promise.allSettled([
        queryClient.invalidateQueries({ queryKey: ['surveys'] }),
        queryClient.invalidateQueries({ queryKey: ['graduates'] }),
        queryClient.invalidateQueries({ queryKey: ['graduate-summary'] }),
        queryClient.invalidateQueries({ queryKey: ['beneficiary', graduateId, 'timeline'] }),
        queryClient.invalidateQueries({ queryKey: ['dashboard-summary'] }),
      ])
    },
    onError: (err) => {
      if (err instanceof ConflictError || err instanceof UserFacingError) {
        void queryClient.invalidateQueries({ queryKey: ['surveys'] })
      }
    },
    onSettled: () => {
      inFlightRef.current = false
    },
  })
  const safeClose = () => {
    if (!send.isPending && !inFlightRef.current) onClose()
  }
  const submit = (e: SubmitEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (readOnly || send.isPending || inFlightRef.current || lockedRef.current || locked) return
    const problem = answerProblem(survey.instrument, answers)
    setError(problem)
    if (problem) return
    inFlightRef.current = true
    send.mutate(undefined, {
      onSuccess: () => onClose(),
      onError: (err) => {
        if (err instanceof ConflictError) {
          lockedRef.current = true
          setLocked(true)
        }
        setError(failure(err))
      },
    })
  }

  return (
    <SidePanel
      open
      onClose={safeClose}
      title={survey.instrument.title}
      subtitle={`Version ${survey.instrument.version}${survey.collectedOn ? `, sent ${formatDate(survey.collectedOn)}` : ''}`}
      footer={
        <>
          <Button type="button" disabled={send.isPending} onClick={safeClose}>
            Close
          </Button>
          {!readOnly && (
            <Button type="submit" form={formId} variant="primary" disabled={send.isPending || locked}>
              {send.isPending ? 'Sending…' : 'Send answers'}
            </Button>
          )}
        </>
      }
    >
      <form id={formId} noValidate aria-busy={send.isPending || undefined} onSubmit={submit} className="space-y-4">
        {error && (
          <p role="alert" className="rounded-lg bg-danger/10 px-3 py-2 text-sm text-danger">
            {error}
          </p>
        )}
        {survey.instrument.questions.map((q) => (
          <label key={q.id} className="block space-y-1.5">
            <span className={labelClass}>{q.text}</span>
            {readOnly ? (
              <p className="whitespace-pre-wrap text-sm text-ink">{answers[q.id] || 'Not answered'}</p>
            ) : q.kind === 'scale' ? (
              <Select disabled={send.isPending || locked} value={answers[q.id] ?? ''} onChange={(v) => setAnswer(q.id, v)}>
                <option value="">Choose 1 (low) to 5 (high)</option>
                {scaleChoices.map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </Select>
            ) : (
              <TextArea
                rows={3}
                disabled={send.isPending || locked}
                maxLength={maxAnswer}
                value={answers[q.id] ?? ''}
                onChange={(e) => setAnswer(q.id, e.target.value)}
              />
            )}
          </label>
        ))}
      </form>
    </SidePanel>
  )
}

const emptySurveys: PortalSurvey[] = []
const surveyDataColumns: Column<PortalSurvey>[] = [
  { header: 'Survey', accessor: (s) => s.instrument.title, sortValue: (s) => s.instrument.title },
  { header: 'Version', accessor: (s) => `v${s.instrument.version}`, sortValue: (s) => s.instrument.version },
  { header: 'Assigned', accessor: (s) => formatDate(s.assignedOn), sortValue: (s) => s.assignedOn },
  { header: 'Due', accessor: (s) => (s.due ? formatDate(s.due) : 'No due date'), sortValue: (s) => s.due },
  {
    header: 'Status',
    accessor: (s) => (s.collectedOn ? `Sent ${formatDate(s.collectedOn)}` : 'Waiting for your answers'),
    sortValue: (s) => s.collectedOn,
  },
]

export function MySurveys() {
  const { graduates, graduateId, setGraduateId, emptyMessage } = usePortalGraduateState()
  const isOwn = useOwnGraduateId(useSignedInUser().memberId) === graduateId
  const [open, setOpen] = useState<PortalSurvey | null>(null)
  const [prevGraduateId, setPrevGraduateId] = useState(graduateId)
  const { data = emptySurveys, isLoading, isError, error, isFetching, refetch } = useQuery({
    queryKey: ['surveys', graduateId],
    queryFn: ({ signal }) => fetchSurveysFor(graduateId, signal),
    enabled: Boolean(graduateId),
  })

  const columns: Column<PortalSurvey>[] = [
    ...surveyDataColumns,
    {
      header: '',
      align: 'right',
      accessor: (s) => (
        <Button type="button" onClick={() => setOpen(s)}>
          {!isOwn ? 'View' : s.collectedOn ? 'View answers' : 'Answer'}
        </Button>
      ),
    },
  ]
  const paged = usePagedRows(data, 'surveys', columns)
  if (graduateId !== prevGraduateId) {
    setPrevGraduateId(graduateId)
    if (open !== null) setOpen(null)
    paged.firstPage()
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-ink">My surveys</h1>
          <p className="text-sm text-ink-soft">
            Surveys assigned to you. Your answers are kept with the date you sent them and the survey version you answered.
          </p>
        </div>
        <PreviewAs
          graduates={graduates}
          value={graduateId}
          onChange={(id) => {
            setGraduateId(id)
            setOpen(null)
            paged.firstPage()
          }}
        />
      </div>
      {!graduateId ? (
        <p className="text-sm text-ink-soft">{emptyMessage}</p>
      ) : isError ? (
        <div className="flex flex-wrap items-center gap-3">
          <p className="text-sm text-danger">{errorText(error, 'Your surveys could not be loaded. Try again shortly.')}</p>
          <Button type="button" size="sm" disabled={isFetching} onClick={() => void refetch()}>
            {isFetching ? 'Trying again…' : 'Try again'}
          </Button>
        </div>
      ) : (
        <div className="space-y-4">
          <Table columns={columns} rows={paged.rows} {...paged.sortProps} rowKey={(s) => s.id} loading={isLoading} emptyMessage="No surveys have been assigned to you." />
          {paged.pagination}
        </div>
      )}
      {graduateId && open && <SurveyPanel key={`${graduateId}:${open.id}`} graduateId={graduateId} survey={open} isOwn={isOwn} onClose={() => setOpen(null)} />}
    </div>
  )
}
