import type { Definition } from '../api/types'
import { conditionOn } from '../model/drafts'
import { kindLabels } from '../model/enums'
import { stepAt } from '../model/steps'

export function ReadOnlyQuestions({ definition }: Readonly<{ definition: Definition }>) {
  if (!definition.questions.length) return <p className="text-sm text-ink-soft">No questions yet.</p>
  return (
    <ol className="divide-y divide-line">
      {definition.questions.map((question, index) => (
        <li key={question.id} className="space-y-0.5 py-3">
          {stepAt(definition, question.id) && <p className="pb-1 text-xs font-semibold text-ink-soft">{stepAt(definition, question.id)?.title}</p>}
          <p className="text-sm font-medium wrap-break-word text-ink">
            {index + 1}. {question.label}
          </p>
          <p className="text-xs text-ink-soft">
            {[kindLabels[question.kind], !question.required && 'optional', conditionOn(definition, question.id) && 'shown only sometimes'].filter(Boolean).join(', ')}
          </p>
        </li>
      ))}
    </ol>
  )
}
