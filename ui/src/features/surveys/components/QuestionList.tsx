import { ArrowDown, ArrowUp, ListPlus, Pencil, Trash2, X } from 'lucide-react'
import { IconButton } from '@/components/ui/Button'
import { StatusPill } from '@/components/ui/StatusPill'
import type { Problem } from '../api/types'
import type { BuilderState } from '../hooks/useBuilder'
import { inputClass } from '@/lib/formStyles'
import { kindLabels, LIMITS } from '../model/enums'
import { conditionOn } from '../model/drafts'
import { stepAt } from '../model/steps'

interface Props {
  builder: BuilderState
  problems: readonly Problem[]
  canEdit: boolean
  onOpen: (id: string) => void
}

const icon = 'size-4'
/** From here on one page gets long. */
const LONG_PAGE = 8

export function QuestionList({ builder, problems, canEdit, onOpen }: Readonly<Props>) {
  const { definition, move, remove, startStep, nameStep, joinStep } = builder
  const { steps } = definition
  const last = definition.questions.length - 1
  if (last < 0) return <p className="text-sm text-ink-soft">No questions yet.</p>
  return (
    <>
      {canEdit && !steps.length && last >= LONG_PAGE && (
        <p className="rounded-lg bg-surface-muted px-3 py-2 text-xs text-ink-soft">A long survey is easier to finish in steps. Use “Start a step” beside the question a new step begins with.</p>
      )}
      <ol className="divide-y divide-line">
        {definition.questions.map((question, index) => {
          const own = problems.filter(({ question_id }) => question_id === question.id)
          const name = `question ${index + 1}`
          const step = stepAt(definition, question.id)
          const place = step ? steps.indexOf(step) + 1 : 0
          return (
            <li key={question.id} className="py-3">
              {step && (
                <div className="mb-3 flex items-center gap-2 rounded-lg bg-surface-muted p-2">
                  <span className="shrink-0 pl-1 text-xs font-medium text-ink-soft">Step {place}</span>
                  <input
                    type="text"
                    autoComplete="off"
                    aria-label={`Title of step ${place}`}
                    className={inputClass}
                    maxLength={LIMITS.stepTitle}
                    value={step.title}
                    disabled={!canEdit}
                    onChange={(e) => nameStep(question.id, e.target.value)}
                  />
                  {canEdit && (
                    <IconButton aria-label={`Remove step ${place} and keep its questions`} onClick={() => joinStep(question.id)}>
                      <X className={icon} aria-hidden="true" />
                    </IconButton>
                  )}
                </div>
              )}
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0 space-y-1">
                  <p className="text-sm font-medium wrap-break-word text-ink">
                    {index + 1}. {question.label}
                  </p>
                  <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-ink-soft">
                    {kindLabels[question.kind]}
                    {!question.required && <span>Optional</span>}
                    {conditionOn(definition, question.id) && <StatusPill label="Shown only sometimes" />}
                    {question.bank_version_id && <StatusPill label="From the bank" />}
                  </p>
                  {own.map(({ code, message }) => (
                    <p key={code + message} className="text-xs text-danger">
                      {message}
                    </p>
                  ))}
                </div>
                {canEdit && (
                  <div className="flex shrink-0 gap-1">
                    <IconButton aria-label={`Start a step at ${name}`} disabled={Boolean(step) || steps.length >= LIMITS.steps} onClick={() => startStep(question.id)}>
                      <ListPlus className={icon} aria-hidden="true" />
                    </IconButton>
                    <IconButton aria-label={`Move ${name} up`} disabled={index === 0} onClick={() => move(question.id, -1)}>
                      <ArrowUp className={icon} aria-hidden="true" />
                    </IconButton>
                    <IconButton aria-label={`Move ${name} down`} disabled={index === last} onClick={() => move(question.id, 1)}>
                      <ArrowDown className={icon} aria-hidden="true" />
                    </IconButton>
                    <IconButton aria-label={`Edit ${name}`} onClick={() => onOpen(question.id)}>
                      <Pencil className={icon} aria-hidden="true" />
                    </IconButton>
                    <IconButton aria-label={`Remove ${name}`} tone="danger" onClick={() => remove(question.id)}>
                      <Trash2 className={icon} aria-hidden="true" />
                    </IconButton>
                  </div>
                )}
              </div>
            </li>
          )
        })}
      </ol>
    </>
  )
}
