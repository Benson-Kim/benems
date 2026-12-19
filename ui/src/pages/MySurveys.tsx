import { useState, type FormEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Table, type Column } from '@/components/ui/Table'
import { ModalButton } from '@/components/ui/Modal'
import { SidePanel } from '@/components/ui/SidePanel'
import { usePagedRows } from '@/components/ui/usePagedRows'
import { inputClass, labelClass } from '@/lib/formStyles'
import { formatDate } from '@/lib/dates'
import { UserFacingError } from '@/lib/errors'
import { ConflictError } from '@/lib/mockStore'
import { answerProblem, maxAnswer, scaleChoices, submitSurvey, surveyGraduates, surveysFor, type PortalSurvey } from '@/lib/surveys'

const failure = (err: unknown) => {
  if (err instanceof ConflictError) return 'This survey changed while you had it open, so nothing was sent. Close it and open it again.'
  return err instanceof UserFacingError ? err.message : 'Your answers could not be sent. Try again.'
}

function SurveyPanel({ graduateId, survey, onClose }: { graduateId: string; survey: PortalSurvey; onClose: () => void }) {
  const queryClient = useQueryClient()
  const [answers, setAnswers] = useState<Record<string, string>>({ ...survey.answers })
  const [error, setError] = useState<string | null>(null)
  const readOnly = survey.collectedOn !== null
  const send = useMutation({
    mutationFn: () => Promise.resolve(submitSurvey(graduateId, survey.id, survey.version, answers)),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['surveys'] })
      onClose()
    },
    onError: (err) => setError(failure(err)),
  })
  const submit = (e: FormEvent) => {
    e.preventDefault()
    const problem = answerProblem(survey.instrument, answers)
    setError(problem)
    if (!problem) send.mutate()
  }

  return (
    <SidePanel
      open
      onClose={onClose}
      title={survey.instrument.title}
      subtitle={`Version ${survey.instrument.version}${readOnly ? `, sent ${formatDate(survey.collectedOn ?? '')}` : ''}`}
      footer={
        <>
          <ModalButton type="button" onClick={onClose}>
            Close
          </ModalButton>
          {!readOnly && (
            <ModalButton type="submit" form="survey-form" variant="primary" disabled={send.isPending}>
              Send answers
            </ModalButton>
          )}
        </>
      }
    >
      <form id="survey-form" noValidate onSubmit={submit} className="space-y-4">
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
              <select className={inputClass} value={answers[q.id] ?? ''} onChange={(e) => setAnswers((a) => ({ ...a, [q.id]: e.target.value }))}>
                <option value="">Choose 1 (low) to 5 (high)</option>
                {scaleChoices.map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>
            ) : (
              <textarea
                className={inputClass}
                rows={3}
                maxLength={maxAnswer}
                value={answers[q.id] ?? ''}
                onChange={(e) => setAnswers((a) => ({ ...a, [q.id]: e.target.value }))}
              />
            )}
          </label>
        ))}
      </form>
    </SidePanel>
  )
}

export function MySurveys() {
  const [graduates] = useState(surveyGraduates)
  const [graduateId, setGraduateId] = useState(() => graduates[0]?.id ?? '')
  const [open, setOpen] = useState<PortalSurvey | null>(null)
  const { data = [], isPending, isError } = useQuery({ queryKey: ['surveys', graduateId], queryFn: () => surveysFor(graduateId) })
  const paged = usePagedRows(data, 'surveys')

  const columns: Column<PortalSurvey>[] = [
    { header: 'Survey', accessor: (s) => s.instrument.title },
    { header: 'Version', accessor: (s) => `v${s.instrument.version}` },
    { header: 'Assigned', accessor: (s) => formatDate(s.assignedOn) },
    { header: 'Due', accessor: (s) => (s.due ? formatDate(s.due) : 'No due date') },
    { header: 'Status', accessor: (s) => (s.collectedOn ? `Sent ${formatDate(s.collectedOn)}` : 'Waiting for your answers') },
    {
      header: '',
      align: 'right',
      accessor: (s) => (
        <ModalButton type="button" onClick={() => setOpen(s)}>
          {s.collectedOn ? 'View answers' : 'Answer'}
        </ModalButton>
      ),
    },
  ]

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-ink">My surveys</h1>
          <p className="text-sm text-ink-soft">
            Surveys assigned to you. Your answers are kept with the date you sent them and the survey version you answered.
          </p>
        </div>
        <label className="block space-y-1.5">
          <span className={labelClass}>Preview the portal as</span>
          <select
            className={inputClass}
            value={graduateId}
            onChange={(e) => {
              setGraduateId(e.target.value)
              paged.firstPage()
            }}
          >
            {graduates.map((g) => (
              <option key={g.id} value={g.id}>
                {g.name}
              </option>
            ))}
          </select>
        </label>
      </div>
      {isError ? (
        <p className="text-sm text-danger">Your surveys could not be loaded. Try again shortly.</p>
      ) : (
        <div className="space-y-4">
          <Table columns={columns} rows={paged.rows} rowKey={(s) => s.id} loading={isPending} emptyMessage="No surveys have been assigned to you." />
          {paged.pagination}
        </div>
      )}
      {open && <SurveyPanel key={open.id} graduateId={graduateId} survey={open} onClose={() => setOpen(null)} />}
    </div>
  )
}
