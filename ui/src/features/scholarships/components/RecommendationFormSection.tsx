import { useState } from 'react'
import { Button } from '@/components/ui/Button'
import { RadioGroup } from '@/components/ui/Toggles'
import type { ApplicationDetail } from '../api/types'
import { useApplicationMutations } from '../hooks/useApplicationMutations'
import { RECOMMENDATIONS, recommendations, type Recommendation } from '../model/enums'
import { longTextProblem, MAX_LONG_TEXT } from '../model/validation'
import { CHOOSE_AGAIN, choiceOn, recommendOffer, type RevisionChoice } from '../model/viewModels'
import { ErrorNote, RefusalNote, Section, TextField } from './parts'

export function RecommendationFormSection({ detail, userId }: Readonly<{ detail: ApplicationDetail; userId: string }>) {
  const form = useApplicationMutations(detail, 'recommend on this application')
  const [chosen, setChosen] = useState<RevisionChoice<Recommendation> | null>(null)
  const recommendation = choiceOn(chosen, detail.current_revision)
  const [rationale, setRationale] = useState('')
  const offer = recommendOffer(detail, userId)
  const { assignment_id: id, assignment_version: version } = detail.viewer
  if (!offer.allowed && !offer.refusal) return null
  if (!offer.allowed || id === null || version === null) {
    return (
      <Section title="Your recommendation">
        <ErrorNote message={form.error} />
        <RefusalNote>{offer.refusal}</RefusalNote>
      </Section>
    )
  }

  const submit = () => {
    if (!recommendation) {
      form.refuse('Choose what you recommend.')
      return
    }
    const problem = longTextProblem(rationale, 'your reasons')
    if (problem) {
      form.refuse(problem)
      return
    }
    form.recommend({ id, version }, { recommendation, rationale: rationale.trim() }, () => {
      setChosen(null)
      setRationale('')
    })
  }

  return (
    <Section title="Your recommendation">
      <form
        noValidate
        aria-label="Your recommendation"
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault()
          submit()
        }}
      >
        <ErrorNote message={form.error} />
        {chosen && !recommendation && <RefusalNote>{CHOOSE_AGAIN}</RefusalNote>}
        <RadioGroup
          name="recommendation"
          legend={`On revision ${detail.current_revision}, I recommend`}
          options={RECOMMENDATIONS}
          optionLabel={(option) => recommendations[option].label}
          value={recommendation ?? undefined}
          disabled={form.busy}
          onChange={(value) => setChosen({ value, revision: detail.current_revision })}
        />
        <TextField
          label="Your reasons"
          hint="Once saved, this cannot be changed for this revision. The graduate never sees it."
          value={rationale}
          onChange={setRationale}
          maxLength={MAX_LONG_TEXT}
          rows={4}
          disabled={form.busy}
        />
        <div className="flex justify-end">
          <Button type="submit" variant="primary" disabled={form.busy}>
            {form.busy ? 'Saving…' : 'Save recommendation'}
          </Button>
        </div>
        {form.modal}
      </form>
    </Section>
  )
}
