import { useState } from 'react'
import { Button } from '@/components/ui/Button'
import { Select } from '@/components/ui/Select'
import { RadioGroup } from '@/components/ui/Toggles'
import { labelClass } from '@/lib/formStyles'
import type { ApplicationDetail } from '../api/types'
import { useApplicationMutations } from '../hooks/useApplicationMutations'
import { useAsking } from '../hooks/useAsking'
import { OUTCOMES, outcomes, recommendations, type Outcome } from '../model/enums'
import { firstProblem, longTextProblem, MAX_LONG_TEXT } from '../model/validation'
import { CHOOSE_AGAIN, choiceOn, decideOffer, decisionConfirmation, supportingChoice, supportingReviews, type RevisionChoice } from '../model/viewModels'
import { ConfirmDialog, ErrorNote, RefusalNote, Section, TextField } from './parts'

export function DecisionFormSection({ detail }: Readonly<{ detail: ApplicationDetail }>) {
  const form = useApplicationMutations(detail, 'record a scholarship decision')
  const [chosen, setChosen] = useState<RevisionChoice<Outcome> | null>(null)
  const outcome = choiceOn(chosen, detail.current_revision)
  const [reviewId, setReviewId] = useState('')
  const [reason, setReason] = useState('')
  const { isAsking, ask, stopAsking } = useAsking(detail.version)
  const offer = decideOffer(detail)
  if (!offer.allowed && !offer.refusal) return null
  if (!offer.allowed) {
    return (
      <Section title="Decision">
        <ErrorNote message={form.error} />
        <RefusalNote>{offer.refusal}</RefusalNote>
        <div className="flex justify-end">
          <Button variant="primary" disabled>
            Record decision
          </Button>
        </div>
      </Section>
    )
  }

  const reviews = supportingReviews(detail)
  const support = supportingChoice(reviews, reviewId)
  const asking = isAsking && outcome && support ? decisionConfirmation(outcome, detail, support) : null
  const review = () => {
    const problem = firstProblem(
      outcome ? null : 'Choose the decision.',
      support ? null : 'Choose the recommendation that supports the decision.',
      longTextProblem(reason, 'the reason'),
    )
    if (problem) {
      form.refuse(problem)
      return
    }
    form.clear()
    ask()
  }
  const confirm = () => {
    if (!outcome || !support) return
    form.decide({ outcome, reason: reason.trim(), supporting_review_id: support.id }, () => {
      stopAsking()
      setChosen(null)
      setReviewId('')
      setReason('')
    })
  }

  return (
    <Section title="Decision">
      <form
        noValidate
        aria-label="Decision"
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault()
          review()
        }}
      >
        {asking === null && <ErrorNote message={form.error} />}
        {chosen && !outcome && <RefusalNote>{CHOOSE_AGAIN}</RefusalNote>}
        <RadioGroup
          name="outcome"
          legend="Decision"
          hideLegend
          options={OUTCOMES}
          optionLabel={(option) => outcomes[option].label}
          value={outcome ?? undefined}
          disabled={form.busy}
          onChange={(value) => setChosen({ value, revision: detail.current_revision })}
        />
        <label className="block space-y-1.5">
          <span className={labelClass}>Recommendation that supports it</span>
          <Select
            value={support?.id ?? ''}
            placeholder="Choose a recommendation"
            disabled={form.busy}
            onChange={setReviewId}
          >
            {reviews.map((row) => (
              <option key={row.id} value={row.id}>
                {row.reviewer_name}: {recommendations[row.recommendation].label}
              </option>
            ))}
          </Select>
        </label>
        <TextField
          label="Reason"
          hint="Kept permanently with the decision. The graduate does not see it."
          value={reason}
          onChange={setReason}
          maxLength={MAX_LONG_TEXT}
          disabled={form.busy}
        />
        <div className="flex justify-end">
          <Button type="submit" variant="primary" disabled={form.busy}>
            Record decision
          </Button>
        </div>
      </form>
      <ConfirmDialog
        asking={asking}
        form={form}
        onConfirm={confirm}
        onClose={stopAsking}
      />
      {form.modal}
    </Section>
  )
}
