import { useState } from 'react'
import type { BankItem, Question, Scope } from '../api/types'
import { useChosenPlace } from '../hooks/useChosenPlace'
import { useBankMutations } from '../hooks/useSurveysWrite'
import { blankQuestion } from '../model/drafts'
import { LIMITS } from '../model/enums'
import { TextField } from './parts'
import { PlaceSelect } from './PlaceSelect'
import { QuestionEditorDrawer } from './QuestionEditorDrawer'

interface Props {
  /** Null adds a new question. */
  item: BankItem | null
  onClose: () => void
  onSaved: () => void
}

/** A question's name can change in place. Its wording is kept, and each change of it becomes a new version. */
export function BankItemDrawer({ item, onClose, onSaved }: Readonly<Props>) {
  const { form, create, edit } = useBankMutations()
  const [name, setName] = useState(item?.name ?? '')
  const [chosen, setChosen] = useState<Scope | null>(null)
  const [start] = useState(() => item?.question ?? blankQuestion('single_select', 'q1'))
  const place = useChosenPlace(chosen)

  const save = (question: Question) => {
    const title = name.trim()
    if (!title) return form.refuse('Give the question a name.')
    if (!item) {
      if (!place) return form.refuse('Choose where the question belongs.')
      return create({ name: title, question, ...place }, onSaved)
    }
    const isReworded = JSON.stringify(question) !== JSON.stringify(item.question)
    const wording = question.kind === 'consent_acknowledgment' ? { ...question, statement_sha256: '' } : question
    const changes = { ...(title !== item.name && { name: title }), ...(isReworded && { question: wording }) }
    if (Object.keys(changes).length) edit(item, changes, onSaved)
    else onSaved()
  }

  return (
    <>
      <QuestionEditorDrawer
        title={item ? 'Edit question' : 'Add to the question bank'}
        isNew={!item}
        question={start}
        condition={null}
        busy={form.busy}
        error={form.error}
        saveLabel="Save"
        onClose={onClose}
        onSave={save}
        extra={
          <>
            <TextField label="Name, to find it by" value={name} maxLength={LIMITS.title} disabled={form.busy} onChange={setName} />
            {!item && <PlaceSelect value={place} disabled={form.busy} onChange={setChosen} />}
          </>
        }
      />
      {form.modal}
    </>
  )
}
