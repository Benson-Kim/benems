import type { ReactNode } from 'react'
import type { Answer, Answers, EvidenceReference, Question } from '../api/types'
import type { Reading } from '../model/answers'
import { pipe } from '../model/logic'
import { QuestionField } from './QuestionField'

interface Props {
  reading: Reading
  /** The questions of the step on the page, or all of them. */
  questions?: readonly Question[]
  typed: Answers
  showsProblems?: boolean
  disabled?: boolean
  onChange: (id: string, value: Answer) => void
  files: (question: EvidenceReference) => ReactNode
}

/** Questions that these answers lead to, numbered through the whole survey. */
export function AnswerForm({ reading: { shown, answers, problems }, questions = shown, typed, showsProblems = false, disabled, onChange, files }: Readonly<Props>) {
  return questions.map((question) => (
    <QuestionField
      key={question.id}
      question={question}
      number={shown.indexOf(question) + 1}
      label={pipe(question.label, shown, answers)}
      help={pipe(question.help_text, shown, answers)}
      value={typed[question.id]}
      problem={showsProblems ? problems[question.id] : undefined}
      disabled={disabled}
      onChange={(value) => onChange(question.id, value)}
      files={files}
    />
  ))
}
