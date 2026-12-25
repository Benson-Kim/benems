import { useState } from 'react'
import type { FormWrite } from '../hooks/useWrite'
import type { Confirmation } from '../model/viewModels'
import { ConfirmActionDialog } from './ConfirmActionDialog'
import { SavedNote } from './parts'

interface Question {
  asking: Confirmation
  act: (text: string, onSaved: () => void) => void
  saved: string
}

/** One list's confirmations and the note that says a step was saved. Render `dialog` and `note` once. */
export function useQuestion(form: FormWrite) {
  const [question, setQuestion] = useState<Question | null>(null)
  const [note, setNote] = useState<string | null>(null)
  return {
    /** The step acts on the row as it was when the question was asked. */
    ask: (asking: Confirmation, act: Question['act'], saved: string) => () => {
      form.clear()
      setNote(null)
      setQuestion({ asking, act, saved })
    },
    say: setNote,
    note: <SavedNote message={note} />,
    dialog: (
      <>
        <ConfirmActionDialog
          asking={question?.asking ?? null}
          form={form}
          onConfirm={(text) =>
            question?.act(text, () => {
              setQuestion(null)
              setNote(question.saved)
            })
          }
          onClose={() => setQuestion(null)}
        />
        {form.modal}
      </>
    ),
  }
}
