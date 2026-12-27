import { useState, type FormEvent, type ReactNode } from 'react'
import { Loaded } from '@/components/records/Loaded'
import { PageHeading } from '@/components/records/PageHeading'
import { ErrorNote, Field } from '@/components/records/parts'
import { Button } from '@/components/ui/Button'
import { TextArea } from '@/components/ui/TextArea'
import { RadioGroup } from '@/components/ui/Toggles'
import { can } from '@/lib/permissions'
import { MAX_REASON } from '@/lib/records/reasons'
import { useSignedInUser } from '@/lib/session'
import type { OwnConsent } from '../api/types'
import { useGiveConsent, useOwnConsent } from '../hooks/useMajority'
import { consentInput, consentProblem, type Answers } from '../model/rules'
import { purposeWords, type ConsentAction } from '../model/words'

const CHOICES = ['granted', 'declined'] as const
const choiceWords: Record<ConsentAction, string> = { granted: 'Yes', declined: 'No' }

function ConsentForm({ asked }: Readonly<{ asked: OwnConsent }>) {
  const { form, give } = useGiveConsent()
  const [given, setGiven] = useState<{ version: string; answers: Answers }>({ version: asked.policy_version, answers: {} })
  // An answer is to the wording it was given under, so new wording starts with none
  const answers = given.version === asked.policy_version ? given.answers : {}
  const [note, setNote] = useState('')
  const submit = (event: FormEvent) => {
    event.preventDefault()
    const problem = consentProblem(asked, answers)
    if (problem) return form.refuse(problem)
    give(consentInput(asked, answers, note))
  }
  return (
    <form onSubmit={submit} className="max-w-2xl space-y-6">
      <PageHeading title="Your record is yours now">
        You are 18, so you decide what happens with your information. When you answer, your record opens to you and closes to your guardians.
      </PageHeading>
      {asked.questions.map(({ purpose, required }) => (
        <RadioGroup
          key={purpose}
          name={purpose}
          legend={`${purposeWords[purpose]}${required ? ' (needed to use the portal)' : ''}`}
          options={CHOICES}
          optionLabel={(choice) => choiceWords[choice]}
          value={answers[purpose]}
          onChange={(action) => setGiven({ version: asked.policy_version, answers: { ...answers, [purpose]: action } })}
        />
      ))}
      <Field label="Anything you want the programme to know (optional)">
        <TextArea rows={3} maxLength={MAX_REASON} value={note} onChange={(e) => setNote(e.target.value)} />
      </Field>
      <ErrorNote message={form.error} />
      <Button type="submit" variant="primary" disabled={form.busy}>
        {form.busy ? 'Saving…' : 'Save my answers'}
      </Button>
      {form.modal}
    </form>
  )
}

function OwnGate({ children }: Readonly<{ children: ReactNode }>) {
  return (
    <Loaded query={useOwnConsent()} what="Your portal">
      {(asked) => (asked.status === 'waiting' ? <ConsentForm asked={asked} /> : children)}
    </Loaded>
  )
}

/** The portal opens once someone who has just become an adult has answered for themselves. Nobody else is asked. */
export function AdultConsentGate({ children }: Readonly<{ children: ReactNode }>) {
  return can(useSignedInUser(), 'portal.adultConsent') ? <OwnGate>{children}</OwnGate> : children
}
