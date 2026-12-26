import type { ReactNode } from 'react'
import type { Answer, Answers, EvidenceReference } from '../api/types'
import type { Reading } from '../model/answers'
import { pipe } from '../model/logic'
import { QuestionField } from './QuestionField'

interface Props {
  reading: Reading
  typed: Answers
  showsProblems?: boolean
  disabled?: boolean
  onChange: (id: string, value: Answer) => void
  files: (question: EvidenceReference) => ReactNode
}

/** The questions that these answers lead to, in order. */
export function AnswerForm({ reading: { shown, answers, problems }, typed, showsProblems = false, disabled, onChange, files }: Readonly<Props>) {
  return shown.map((question, index) => (
    <QuestionField
      key={question.id}
      question={question}
      number={index + 1}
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
