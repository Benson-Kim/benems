import { useState } from 'react'
import { Button } from '@/components/ui/Button'
import { RadioGroup } from '@/components/ui/Toggles'
import type { ApplicationDetail } from '../api/types'
import { useApplicationMutations } from '../hooks/useApplicationMutations'
import { useAsking } from '../hooks/useAsking'
import type { ReconsiderationAwardAction } from '../model/enums'
import { MAX_REASON, reasonProblem } from '../model/validation'
import { reconsiderChoices, reconsiderConfirmation, reconsiderOffer } from '../model/viewModels'
import { ConfirmDialog, ErrorNote, RefusalNote, Section, TextField } from './parts'

const choiceLabels: Record<ReconsiderationAwardAction, string> = {
  HOLD: 'Put the award on hold until the new decision',
  CANCEL: 'Cancel the award now',
}

export function ReconsiderationFormSection({ detail }: Readonly<{ detail: ApplicationDetail }>) {
  const form = useApplicationMutations(detail, 'reopen a scholarship decision')
  const [reason, setReason] = useState('')
  const [action, setAction] = useState<ReconsiderationAwardAction>('HOLD')
  const { isAsking, ask, stopAsking } = useAsking(detail.version)
  const offer = reconsiderOffer(detail)
  if (!offer.allowed) {
    return offer.refusal ? (
      <Section title="Reconsider the decision">
        <RefusalNote>{offer.refusal}</RefusalNote>
      </Section>
    ) : null
  }
  const choices = reconsiderChoices(detail.award)

  const submit = () => {
    const problem = reasonProblem(reason)
    if (problem) {
      form.refuse(problem)
      return
    }
    form.clear()
    ask()
  }

  return (
    <Section title="Reconsider the decision">
      <form
        noValidate
        aria-label="Reconsider the decision"
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault()
          submit()
        }}
      >
        {!isAsking && <ErrorNote message={form.error} />}
        <TextField
          label="Why is it being reopened?"
          hint="Kept in the case history. The graduate and the reviewers do not see it."
          value={reason}
          onChange={setReason}
          maxLength={MAX_REASON}
          disabled={form.busy}
        />
        {choices.length > 0 && (
          <RadioGroup
            name="award-action"
            legend="What happens to the award"
            options={choices}
            optionLabel={(option) => choiceLabels[option]}
            value={action}
            disabled={form.busy}
            onChange={setAction}
          />
        )}
        <div className="flex justify-end">
          <Button type="submit" disabled={form.busy}>
            Reopen decision
          </Button>
        </div>
      </form>
      <ConfirmDialog
        asking={isAsking ? reconsiderConfirmation(action, choices.length > 0) : null}
        form={form}
        onClose={stopAsking}
        onConfirm={() =>
          form.reconsider({ reason: reason.trim(), award_action: choices.length > 0 ? action : 'HOLD' }, () => {
            stopAsking()
            setReason('')
          })
        }
      />
      {form.modal}
    </Section>
  )
}
