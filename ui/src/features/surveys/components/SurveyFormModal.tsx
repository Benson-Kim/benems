import { useId, useState, type SubmitEvent } from 'react'
import { Button } from '@/components/ui/Button'
import { Modal } from '@/components/ui/Modal'
import type { Instrument, Scope, VersionSummary } from '../api/types'
import { useChosenPlace } from '../hooks/useChosenPlace'
import { useInstrumentMutations } from '../hooks/useSurveysWrite'
import { LIMITS } from '../model/enums'
import { ErrorNote, TextField } from './parts'
import { PlaceSelect } from './PlaceSelect'

interface Props {
  /** The version to copy. Left out, the survey starts empty. */
  copyOf?: { instrument: Instrument; version: VersionSummary }
  onClose: () => void
  onSaved: (saved: Instrument) => void
}

export function SurveyFormModal({ copyOf, onClose, onSaved }: Readonly<Props>) {
  const formId = useId()
  const { form, create, clone } = useInstrumentMutations()
  const [code, setCode] = useState('')
  const [title, setTitle] = useState('')
  const [chosen, setChosen] = useState<Scope | null>(null)
  const place = useChosenPlace(chosen)
  const action = copyOf ? 'Make a copy' : 'Add survey'

  const submit = (e: SubmitEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (form.busy) return
    if (!code.trim()) return form.refuse('Give the survey a code.')
    if (!copyOf && !title.trim()) return form.refuse('Give the survey a title.')
    if (!place) return form.refuse('Choose where the survey belongs.')
    if (copyOf) clone(copyOf.instrument.id, { code: code.trim(), version_id: copyOf.version.id, ...place }, onSaved)
    else create({ code: code.trim(), definition: { title: title.trim(), introduction: '', questions: [], rules: [], steps: [] }, ...place }, onSaved)
  }

  return (
    <Modal
      open
      onClose={() => !form.busy && onClose()}
      title={copyOf ? `Copy “${copyOf.version.title}”` : 'New survey'}
      footer={
        <>
          <Button disabled={form.busy} onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" form={formId} variant="primary" disabled={form.busy}>
            {form.busy ? 'Saving…' : action}
          </Button>
        </>
      }
    >
      <form id={formId} noValidate onSubmit={submit} className="space-y-4">
        <ErrorNote message={form.error} />
        <TextField label="Code" value={code} maxLength={LIMITS.code} placeholder="YEARLY-CHECK-IN" disabled={form.busy} onChange={setCode} />
        {!copyOf && <TextField label="Title, as people answering see it" value={title} maxLength={LIMITS.title} disabled={form.busy} onChange={setTitle} />}
        <PlaceSelect value={place} disabled={form.busy} onChange={setChosen} />
      </form>
    </Modal>
  )
}
