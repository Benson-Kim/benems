import { ArrowDown, ArrowUp, Pencil, Trash2 } from 'lucide-react'
import { IconButton } from '@/components/ui/Button'
import { StatusPill } from '@/components/ui/StatusPill'
import type { Problem } from '../api/types'
import type { BuilderState } from '../hooks/useBuilder'
import { kindLabels } from '../model/enums'
import { conditionOn } from '../model/drafts'

interface Props {
  builder: BuilderState
  problems: readonly Problem[]
  canEdit: boolean
  onOpen: (id: string) => void
}

const icon = 'size-4'

export function QuestionList({ builder, problems, canEdit, onOpen }: Readonly<Props>) {
  const { definition, move, remove } = builder
  const last = definition.questions.length - 1
  if (last < 0) return <p className="text-sm text-ink-soft">No questions yet.</p>
  return (
    <ol className="divide-y divide-line">
      {definition.questions.map((question, index) => {
        const own = problems.filter(({ question_id }) => question_id === question.id)
        const name = `question ${index + 1}`
        return (
          <li key={question.id} className="flex items-start justify-between gap-3 py-3">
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
          </li>
        )
      })}
    </ol>
  )
}
