import { useState } from 'react'
import { ConfirmActionDialog } from '@/components/records/ConfirmActionDialog'
import { FormDrawer } from '@/components/records/FormDrawer'
import { Card, SectionHeading } from '@/components/records/layout'
import { Loaded } from '@/components/records/Loaded'
import { Field, LoadMore, TextField } from '@/components/records/parts'
import { Button } from '@/components/ui/Button'
import { Select } from '@/components/ui/Select'
import { StatusPill } from '@/components/ui/StatusPill'
import { TextArea } from '@/components/ui/TextArea'
import { formatDate } from '@/lib/dates'
import { can } from '@/lib/permissions'
import type { Confirmation } from '@/lib/records/types'
import { useSignedInUser } from '@/lib/session'
import type { ConsentingAdult, SponsorshipCard } from '../api/types'
import { useCards, useConsentingAdults } from '../hooks/queries'
import { useCardMutations } from '../hooks/useDonorMutations'
import { cardInput, cardProblem, MAX_FIRST_NAME, MAX_STAGE, MAX_TEXT } from '../model/validation'
import { agreedTo, cardBadge } from '../model/words'

type Decision = 'approve' | 'withdraw'

const QUESTIONS: Record<Decision, Confirmation> = {
  approve: { title: 'Show this card to the donor?', consequence: 'The donor can read it straight away, for as long as the person agrees.', confirm: 'Approve card' },
  withdraw: { title: 'Withdraw this card?', consequence: 'The donor can no longer read it. A new card would need approval again.', confirm: 'Withdraw', permanent: true },
}

const END_CONSENT: Confirmation = {
  title: 'End this consent?',
  consequence: 'Do this when the person asked you to. The donor can no longer read about them. Only they can agree again, in their own portal.',
  confirm: 'End consent',
  permanent: true,
}

function AgreedAdult({ donorId, adult }: Readonly<{ donorId: string; adult: ConsentingAdult }>) {
  const { form, endConsent } = useCardMutations(donorId)
  const [isAsking, setIsAsking] = useState(false)
  const close = () => {
    form.clear()
    setIsAsking(false)
  }
  return (
    <li className="flex flex-wrap items-center justify-between gap-3 py-2">
      <div className="min-w-0">
        <p className="wrap-break-word text-sm font-medium text-ink">
          {adult.full_name} ({adult.kh_code})
        </p>
        <p className="text-xs text-ink-soft">
          {agreedTo(adult.granted_fields)} Until {formatDate(adult.expires_at)}.
          {!adult.is_live && ' Not in effect now, but it could be again.'}
        </p>
      </div>
      <Button size="sm" aria-label={`End consent of ${adult.full_name}`} onClick={() => setIsAsking(true)}>
        End consent
      </Button>
      <ConfirmActionDialog asking={isAsking ? END_CONSENT : null} form={form} onConfirm={() => endConsent(adult.beneficiary_id, close)} onClose={close} />
      {form.modal}
    </li>
  )
}

function CardDrawer({ donorId, adults, onClose }: Readonly<{ donorId: string; adults: readonly ConsentingAdult[]; onClose: () => void }>) {
  const { form, prepare } = useCardMutations(donorId)
  const [adultId, setAdultId] = useState(adults[0]?.beneficiary_id ?? '')
  const [firstName, setFirstName] = useState('')
  const [stage, setStage] = useState('')
  const [story, setStory] = useState('')
  const adult = adults.find(({ beneficiary_id }) => beneficiary_id === adultId)
  const agreed = adult?.granted_fields ?? []

  const submit = () => {
    if (!adult) return form.refuse('Choose who the card is about.')
    const input = cardInput(adult, { display_first_name: firstName, programme_stage_label: stage, approved_narrative: story })
    const problem = cardProblem(input)
    if (problem) return form.refuse(problem)
    prepare(input, onClose)
  }
  return (
    <FormDrawer
      title="Prepare a card"
      subtitle="Write only what the person agreed to. Leave out full names, places, schools and ways to reach them."
      submitLabel="Send for approval"
      form={form}
      onSubmit={submit}
      onClose={onClose}
    >
      <Field label="Adult">
        <Select
          value={adultId}
          onChange={(id) => {
            setAdultId(id)
            setFirstName('')
            setStage('')
            setStory('')
          }}
        >
          {adults.map((one) => (
            <option key={one.beneficiary_id} value={one.beneficiary_id}>
              {one.full_name} ({one.kh_code}), until {formatDate(one.expires_at)}
            </option>
          ))}
        </Select>
      </Field>
      {agreed.includes('first_name') && <TextField label="First name" value={firstName} maxLength={MAX_FIRST_NAME} onChange={setFirstName} />}
      {agreed.includes('programme_stage') && <TextField label="Stage in the programme" value={stage} maxLength={MAX_STAGE} onChange={setStage} />}
      {agreed.includes('narrative') && (
        <Field label="Story">
          <TextArea rows={8} maxLength={MAX_TEXT} value={story} onChange={(e) => setStory(e.target.value)} />
        </Field>
      )}
    </FormDrawer>
  )
}

function StaffCard({ donorId, card }: Readonly<{ donorId: string; card: SponsorshipCard }>) {
  const user = useSignedInUser()
  const { form, decide } = useCardMutations(donorId)
  const [asking, setAsking] = useState<Decision | null>(null)
  const isWaiting = card.status === 'waiting_for_approval'
  const isOwn = card.prepared_by_id === user.accountId
  const close = () => {
    form.clear()
    setAsking(null)
  }
  return (
    <Card>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h3 className="wrap-break-word font-semibold text-ink">{card.display_first_name || 'No first name'}</h3>
        <StatusPill {...cardBadge[card.status]} />
      </div>
      {card.programme_stage_label && <p className="text-xs text-ink-soft">{card.programme_stage_label}</p>}
      {card.approved_narrative && <p className="wrap-break-word whitespace-pre-line text-sm text-ink">{card.approved_narrative}</p>}
      <p className="text-xs text-ink-soft">{agreedTo(card.agreed_fields)}</p>
      {card.status !== 'withdrawn' && (
        <div className="flex flex-wrap items-center gap-2">
          {isWaiting && !isOwn && can(user, 'sponsorship.approveCard') && (
            <Button size="sm" variant="primary" onClick={() => setAsking('approve')}>
              Approve
            </Button>
          )}
          {can(user, 'sponsorship.prepareCard') && (
            <Button size="sm" onClick={() => setAsking('withdraw')}>
              Withdraw
            </Button>
          )}
          {isWaiting && isOwn && <p className="text-xs text-ink-soft">Someone else has to approve the card you prepared.</p>}
        </div>
      )}
      <ConfirmActionDialog asking={asking && QUESTIONS[asking]} form={form} onConfirm={() => asking && decide(card.id, asking, close)} onClose={close} />
      {form.modal}
    </Card>
  )
}

/** Listed while named sponsorship is off too: consents count again once it is on. */
export function AgreedAdults({ donorId, whenNone }: Readonly<{ donorId: string; whenNone?: string }>) {
  return (
    <Loaded query={useConsentingAdults(donorId)} what="The adults who agreed">
      {(items) =>
        items.length === 0 ? (
          whenNone && <p className="text-sm text-ink-soft">{whenNone}</p>
        ) : (
          <ul className="divide-y divide-line" aria-label="Adults who agreed">
            {items.map((adult) => (
              <AgreedAdult key={adult.beneficiary_id} donorId={donorId} adult={adult} />
            ))}
          </ul>
        )
      }
    </Loaded>
  )
}

export function SponsorshipCards({ donorId }: Readonly<{ donorId: string }>) {
  const adults = useConsentingAdults(donorId)
  const { list, rows } = useCards(donorId)
  const [isAdding, setIsAdding] = useState(false)
  const ready = (adults.data ?? []).filter((adult) => adult.is_live)
  return (
    <section className="space-y-4">
      <SectionHeading title="Sponsorship cards">
        {ready.length > 0 && (
          <Button size="sm" variant="primary" onClick={() => setIsAdding(true)}>
            Prepare a card
          </Button>
        )}
      </SectionHeading>
      <AgreedAdults donorId={donorId} whenNone="No adult you can see has agreed to this donor reading about them. They answer in their own portal." />
      <Loaded query={list} what="The cards">
        {() => (
          <>
            <div className="grid gap-4 lg:grid-cols-2">
              {rows.map((one) => (
                <StaffCard key={one.id} donorId={donorId} card={one} />
              ))}
            </div>
            <LoadMore list={list} what="cards" />
          </>
        )}
      </Loaded>
      {isAdding && <CardDrawer donorId={donorId} adults={ready} onClose={() => setIsAdding(false)} />}
    </section>
  )
}
