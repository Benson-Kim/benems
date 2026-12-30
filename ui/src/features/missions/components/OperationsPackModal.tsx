import { useId, useState, type SubmitEvent } from 'react'
import { Button } from '@/components/ui/Button'
import { Modal } from '@/components/ui/Modal'
import { TextArea } from '@/components/ui/TextArea'
import type { Mission, OperationsPack } from '../api/types'
import { usePackMutations } from '../hooks/usePackMutations'
import { MAX_PURPOSE, purposeProblem } from '../model/validation'
import { ErrorNote, Field } from './parts'

interface Props {
  trip: Mission
  onClose: () => void
  onPrepared: (pack: OperationsPack) => void
}

export function OperationsPackModal({ trip, onClose, onPrepared }: Readonly<Props>) {
  const formId = useId()
  const { form, prepare } = usePackMutations()
  const [purpose, setPurpose] = useState('')

  const submit = (e: SubmitEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (form.busy) return
    const problem = purposeProblem(purpose)
    if (problem) return form.refuse(problem)
    prepare(trip.id, purpose.trim(), onPrepared)
  }

  return (
    <>
      <Modal
        open
        onClose={() => !form.busy && onClose()}
        title="Prepare an operations pack"
        footer={
          <>
            <Button disabled={form.busy} onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" form={formId} variant="primary" disabled={form.busy}>
              {form.busy ? 'Preparing…' : 'Prepare pack'}
            </Button>
          </>
        }
      >
        <form id={formId} noValidate onSubmit={submit} className="space-y-4">
          <p className="text-sm text-ink">
            The pack holds the plan as it is now, at revision {trip.programme_revision}: dates, places, sessions, logistics, planned counts and the names of the adults
            who are responsible for something or booked as volunteers. The travelling party and the guests of a retreat are not listed. It never holds a student’s name, private contact details, or medical or safeguarding records. Only you can download it, for 24 hours, and every
            download is recorded.
          </p>
          <ErrorNote message={form.error} />
          <Field label="What is it for?">
            <TextArea rows={3} maxLength={MAX_PURPOSE} value={purpose} disabled={form.busy} placeholder="Printed for the drivers and the kitchen team" onChange={(e) => setPurpose(e.target.value)} />
          </Field>
          <p className="text-xs text-ink-soft">You are asked for a sign-in code before the pack is prepared.</p>
        </form>
      </Modal>
      {form.modal}
    </>
  )
}
