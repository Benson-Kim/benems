import { useId, useState, type SubmitEvent } from 'react'
import { Button } from '@/components/ui/Button'
import { SidePanel } from '@/components/ui/SidePanel'
import { TextArea } from '@/components/ui/TextArea'
import { formatDateTime } from '@/lib/dates'
import type { AnswerSet, AnswerSetSummary } from '../api/types'
import { useAnswerSet, useRemarks } from '../hooks/queries'
import { useOpenFile } from '../hooks/useFileAnswer'
import { useSurveysAccess } from '../hooks/useSurveysAccess'
import { useRemarkMutations } from '../hooks/useSurveysWrite'
import { withFiles } from '../model/answers'
import { LIMITS } from '../model/enums'
import { ANSWERS_WORDS, failureOf } from '../model/errors'
import { pipe, visibleQuestions } from '../model/logic'
import { inWords } from '../model/spoken'
import { ErrorNote, Field, LoadFailure, LoadMore } from './parts'

export function AnswerSetDrawer({ summary, onClose }: Readonly<{ summary: AnswerSetSummary; onClose: () => void }>) {
  const { data, error, isPending, isFetching, refetch } = useAnswerSet(summary.id)
  return (
    <SidePanel open width="max-w-xl" onClose={onClose} title={summary.full_name} subtitle={`${summary.kh_code}, sent ${formatDateTime(summary.submitted_at)}`}>
      <div className="space-y-6">
        {isPending && <p className="text-sm text-ink-soft">Loading…</p>}
        {error && <LoadFailure message={failureOf(error, 'These answers could not be loaded. Try again shortly.', ANSWERS_WORDS).message} retry={refetch} busy={isFetching} />}
        {data && <GivenAnswers given={data} />}
        <Notes answerSetId={summary.id} />
      </div>
    </SidePanel>
  )
}

export function GivenAnswers({ given }: Readonly<{ given: AnswerSet }>) {
  const { open, opening, error } = useOpenFile()
  const { definition, answers, files } = given
  // The questions this person was asked, whether or not they answered each one.
  const shown = visibleQuestions(definition, withFiles(answers, files))
  return (
    <div className="space-y-4">
      {shown.map((question) => {
        const lines = inWords(question, answers[question.id])
        const attached = files.filter(({ question_id }) => question_id === question.id)
        return (
          <div key={question.id} className="space-y-1">
            <p className="text-xs font-medium wrap-break-word text-ink-soft">{pipe(question.label, shown, answers)}</p>
            {lines.map((line) => (
              <p key={line} className="text-sm wrap-break-word whitespace-pre-wrap text-ink">
                {line}
              </p>
            ))}
            {attached.map((file) =>
              file.file_name === null ? (
                <p key={file.document_id} className="text-sm text-ink-soft">
                  A file was sent. Your access does not cover opening it.
                </p>
              ) : (
                <Button key={file.document_id} size="sm" disabled={opening !== null} onClick={() => void open(file.document_id)}>
                  {opening === file.document_id ? 'Opening…' : file.file_name}
                </Button>
              ),
            )}
            {!lines.length && !attached.length && <p className="text-sm text-ink-soft">Not answered</p>}
          </div>
        )
      })}
      <ErrorNote message={error} />
    </div>
  )
}

function Notes({ answerSetId }: Readonly<{ answerSetId: string }>) {
  const formId = useId()
  const { canManage } = useSurveysAccess()
  const { list, rows } = useRemarks(answerSetId)
  const { form, create } = useRemarkMutations(answerSetId)
  const [body, setBody] = useState('')
  const submit = (e: SubmitEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (form.busy) return
    if (!body.trim()) return form.refuse('Write the note first.')
    create(body.trim(), () => setBody(''))
  }
  return (
    <section className="space-y-3 border-t border-line pt-5">
      <h3 className="text-sm font-semibold text-ink">Staff notes</h3>
      <p className="text-xs text-ink-soft">The person who answered never sees these.</p>
      {list.isError && !list.isFetchNextPageError && <LoadFailure message={failureOf(list.error, 'The notes could not be loaded. Try again shortly.', ANSWERS_WORDS).message} retry={list.refetch} busy={list.isFetching} />}
      <ul className="space-y-3">
        {rows.map((note) => (
          <li key={note.id} className="rounded-lg bg-surface-muted px-3 py-2">
            <p className="text-sm wrap-break-word whitespace-pre-wrap text-ink">{note.body}</p>
            <p className="text-xs text-ink-soft">{formatDateTime(note.created_at)}</p>
          </li>
        ))}
      </ul>
      <LoadMore list={list} what="notes" />
      {canManage && (
        <form id={formId} noValidate onSubmit={submit} className="space-y-2">
          <ErrorNote message={form.error} />
          <Field label="Add a note">
            <TextArea rows={3} maxLength={LIMITS.note} value={body} disabled={form.busy} onChange={(e) => setBody(e.target.value)} />
          </Field>
          <Button type="submit" size="sm" disabled={form.busy}>
            {form.busy ? 'Saving…' : 'Add note'}
          </Button>
        </form>
      )}
      {form.modal}
    </section>
  )
}
