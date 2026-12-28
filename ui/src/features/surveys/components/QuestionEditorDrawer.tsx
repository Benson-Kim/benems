import { useId, useState, type ReactNode, type SubmitEvent } from 'react'
import { Button } from '@/components/ui/Button'
import { Select } from '@/components/ui/Select'
import { SidePanel } from '@/components/ui/SidePanel'
import { TextArea } from '@/components/ui/TextArea'
import { Checkbox } from '@/components/ui/Toggles'
import type { Condition, Question, QuestionKind } from '../api/types'
import { blankQuestion, comparison, conditionProblem, questionProblem, tidied } from '../model/drafts'
import { kindLabels, LIMITS, QUESTION_KINDS } from '../model/enums'
import { isRepeatable } from '../model/logic'
import { ConditionEditor } from './ConditionEditor'
import { FigureSelect } from './FigureSelect'
import { KindFields } from './KindFields'
import { ErrorNote, Field } from './parts'

interface Props {
  title: string
  question: Question
  condition: Condition | null
  /** The questions before this one, with their numbers. Left out where a question stands alone, as in the question bank. */
  earlier?: readonly { question: Question; number: number }[]
  /** Whether the kind can still change. Conditions and the question bank rely on it afterwards. */
  isNew: boolean
  busy?: boolean
  error?: string | null
  /** Fields that belong to where the question is kept. */
  extra?: ReactNode
  saveLabel: string
  onClose: () => void
  onSave: (question: Question, condition: Condition | null) => void
}

export function QuestionEditorDrawer({ title, question, condition, earlier, isNew, busy = false, error = null, extra, saveLabel, onClose, onSave }: Readonly<Props>) {
  const formId = useId()
  const [draft, setDraft] = useState(question)
  const [when, setWhen] = useState(condition)
  const [problem, setProblem] = useState<string | null>(null)
  const repeatable = earlier?.filter((one) => isRepeatable(one.question)) ?? []

  const submit = (e: SubmitEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (busy) return
    const found = questionProblem(draft) ?? (when && conditionProblem(when))
    setProblem(found)
    if (!found) onSave(draft, when && tidied(when))
  }
  // The label and help carry over to the new kind; the rest belongs to the old one.
  const changeKind = (kind: string) => setDraft(({ id, label, help_text, required, eligibility_safe }) => ({ ...blankQuestion(kind as QuestionKind, id), label, help_text, required, eligibility_safe }) as Question)

  return (
    <SidePanel
      open
      width="max-w-xl"
      onClose={() => !busy && onClose()}
      title={title}
      footer={
        <>
          <Button disabled={busy} onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" form={formId} variant="primary" disabled={busy}>
            {busy ? 'Saving…' : saveLabel}
          </Button>
        </>
      }
    >
      <form id={formId} noValidate onSubmit={submit} className="space-y-5">
        <ErrorNote message={problem ?? error} />
        {extra}
        <Field label="Kind">
          <Select value={draft.kind} disabled={busy || !isNew} onChange={changeKind}>
            {QUESTION_KINDS.map((kind) => (
              <option key={kind} value={kind}>
                {kindLabels[kind]}
              </option>
            ))}
          </Select>
        </Field>
        <div className="space-y-2">
          <Field label="Question">
            <TextArea rows={2} maxLength={LIMITS.label} value={draft.label} disabled={busy} onChange={(e) => setDraft({ ...draft, label: e.target.value.replace(/\n/g, ' ') })} />
          </Field>
          {repeatable.length > 0 && (
            <Select aria-label="Repeat an earlier answer in the question" value="" disabled={busy} placeholder="Repeat an earlier answer…" onChange={(id) => id && setDraft({ ...draft, label: `${draft.label}{{${id}}}` })}>
              {repeatable.map(({ question: { id, label }, number }) => (
                <option key={id} value={id}>
                  {`${number}. ${label}`}
                </option>
              ))}
            </Select>
          )}
          <FigureSelect to="the question" disabled={busy} onAdd={(mention) => setDraft({ ...draft, label: draft.label + mention })} />
        </div>
        <Field label="Help, shown under the question">
          <TextArea rows={2} maxLength={LIMITS.label} value={draft.help_text} disabled={busy} onChange={(e) => setDraft({ ...draft, help_text: e.target.value })} />
        </Field>
        <KindFields question={draft} disabled={busy} onChange={setDraft} />
        <div className="flex flex-col items-start gap-2">
          <Checkbox label="It must be answered" checked={draft.required} disabled={busy} onChange={(e) => setDraft({ ...draft, required: e.target.checked })} />
          <Checkbox label="The answer may count towards a decision about eligibility" checked={draft.eligibility_safe} disabled={busy} onChange={(e) => setDraft({ ...draft, eligibility_safe: e.target.checked })} />
        </div>
        {earlier && earlier.length > 0 && (
          <div className="space-y-2">
            <p className="text-sm font-semibold text-ink">When it is shown</p>
            {when ? (
              <ConditionEditor condition={when} earlier={earlier} disabled={busy} onChange={setWhen} />
            ) : (
              <div className="flex flex-wrap items-center gap-3">
                <p className="text-sm text-ink-soft">Always.</p>
                <Button size="sm" disabled={busy} onClick={() => setWhen(comparison(earlier[earlier.length - 1].question))}>
                  Show only sometimes
                </Button>
              </div>
            )}
          </div>
        )}
      </form>
    </SidePanel>
  )
}
