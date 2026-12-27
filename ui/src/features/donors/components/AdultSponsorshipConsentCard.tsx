import { useState, type SubmitEvent } from 'react'
import { ConfirmActionDialog } from '@/components/records/ConfirmActionDialog'
import { Card } from '@/components/records/layout'
import { ErrorNote, Field } from '@/components/records/parts'
import { Button } from '@/components/ui/Button'
import { DateField } from '@/components/ui/DateField'
import { StatusPill } from '@/components/ui/StatusPill'
import { Checkbox } from '@/components/ui/Toggles'
import { addDays, formatDate, orgTodayIso } from '@/lib/dates'
import type { Confirmation } from '@/lib/records/types'
import type { SponsorshipOffer } from '../api/types'
import { useConsentMutations } from '../hooks/useDonorMutations'
import { consentProblem, endOfDay, LONGEST_CONSENT_DAYS } from '../model/validation'
import { shareFieldWords, type ShareField } from '../model/words'
import { ShareFields } from './ShareFields'

function ConsentForm({ offer, policyId }: Readonly<{ offer: SponsorshipOffer; policyId: string }>) {
  const { form, grant } = useConsentMutations()
  const [fields, setFields] = useState<ShareField[]>([])
  const [until, setUntil] = useState('')
  const [knowsAbroad, setKnowsAbroad] = useState(false)
  const today = orgTodayIso()
  const submit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault()
    const input = { donor_id: offer.donor_id, policy_id: policyId, fields, cross_border_acknowledged: knowsAbroad, expires_at: endOfDay(until), note: '' }
    const problem = consentProblem(input)
    if (problem) return form.refuse(problem)
    grant(input, () => undefined)
  }
  return (
    <form noValidate onSubmit={submit} className="space-y-4">
      <p className="wrap-break-word whitespace-pre-line text-sm text-ink">{offer.legal_basis_summary}</p>
      <p className="text-sm text-ink-soft">
        You do not have to agree, and your support stays the same either way. Staff write a card and a second person checks it before the donor reads it.
      </p>
      <ShareFields legend="What may this donor read?" allowed={offer.allowed_fields} chosen={fields} onChange={setFields} />
      <Field label="Until which day?">
        <DateField value={until} min={today} max={addDays(today, LONGEST_CONSENT_DAYS)} onChange={setUntil} />
      </Field>
      <Checkbox label="I know this donor may read it in another country." checked={knowsAbroad} onChange={(e) => setKnowsAbroad(e.target.checked)} />
      <ErrorNote message={form.error} />
      <Button type="submit" variant="primary" disabled={form.busy}>
        {form.busy ? 'Saving…' : 'I agree'}
      </Button>
      {form.modal}
    </form>
  )
}

const TAKE_BACK: Confirmation = {
  title: 'Stop sharing with this donor?',
  consequence: 'The donor can no longer read anything about you, from this moment. What they already saved stays with them. Your support does not change.',
  confirm: 'Stop sharing',
}

function GivenAnswer({ offer, answer }: Readonly<{ offer: SponsorshipOffer; answer: NonNullable<SponsorshipOffer['answer']> }>) {
  const { form, revoke } = useConsentMutations()
  const [isAsking, setIsAsking] = useState(false)
  const close = () => {
    form.clear()
    setIsAsking(false)
  }
  return (
    <div className="space-y-3">
      <p className="text-sm text-ink">
        You agreed on {formatDate(answer.created_at)}
        {answer.expires_at && `, until ${formatDate(answer.expires_at)}`}, that this donor may read:
      </p>
      <ul className="list-disc space-y-1 pl-5 text-sm text-ink">
        {answer.fields.map((field) => (
          <li key={field}>{shareFieldWords[field]}</li>
        ))}
      </ul>
      <Button variant="danger" onClick={() => setIsAsking(true)}>
        Stop sharing
      </Button>
      <ConfirmActionDialog asking={isAsking ? TAKE_BACK : null} form={form} onConfirm={() => revoke(offer.donor_id, answer.id, close)} onClose={close} />
      {form.modal}
    </div>
  )
}

/** One donor, and what the signed-in adult lets them read. */
export function AdultSponsorshipConsentCard({ offer }: Readonly<{ offer: SponsorshipOffer }>) {
  const { answer, policy_id } = offer
  // An answer that is not in effect now could be again, so it can always be taken back
  const given = answer?.consent_action === 'GRANTED' ? answer : null
  const canAgree = offer.can_agree && !offer.is_live
  return (
    <Card>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="wrap-break-word font-semibold text-ink">{offer.donor_name}</h2>
        <StatusPill label={offer.is_live ? 'Sharing' : 'Not sharing'} tone={offer.is_live ? 'bg-success/10 text-success' : undefined} />
      </div>
      {given && !offer.is_live && <p className="text-sm text-ink-soft">Your answer is not in effect now, so this donor reads nothing about you.</p>}
      {given && <GivenAnswer offer={offer} answer={given} />}
      {answer?.ended_by_staff && (
        <p className="text-sm text-ink-soft">
          Staff ended this on {formatDate(answer.created_at)} because you asked them to. If you did not ask, tell the organization.
        </p>
      )}
      {canAgree && policy_id && <ConsentForm key={policy_id} offer={offer} policyId={policy_id} />}
      {!given && !canAgree && <p className="text-sm text-ink-soft">This donor cannot read anything about you.</p>}
    </Card>
  )
}
