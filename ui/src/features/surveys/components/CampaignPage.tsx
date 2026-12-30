import { useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { ConfirmActionDialog } from '@/components/records/ConfirmActionDialog'
import { Button } from '@/components/ui/Button'
import { StatusPill } from '@/components/ui/StatusPill'
import { formatDate } from '@/lib/dates'
import type { Campaign } from '../api/types'
import { useAudience, useCampaign } from '../hooks/queries'
import { useSurveysAccess } from '../hooks/useSurveysAccess'
import { useCampaignMutations } from '../hooks/useSurveysWrite'
import { confirmClose, confirmDelete, confirmOpen } from '../model/confirmations'
import { campaignStates, modeLabels } from '../model/enums'
import { answeredOf } from '../model/privacy'
import { CAMPAIGN_WORDS, failureOf, isNoLongerOpen } from '../model/errors'
import { AnswerSets } from './AnswerSets'
import { CampaignFormDrawer } from './CampaignFormDrawer'
import { BackLink, ErrorNote, LoadFailure, Panel } from './parts'
import { PrivacyBadge } from './PrivacyBadge'
import { ResultsPanel } from './ResultsPanel'

export function CampaignPage() {
  const { campaignId = '' } = useParams()
  const { data, error, isPending, isFetching, refetch } = useCampaign(campaignId)
  const isClosed = isNoLongerOpen(error)
  return (
    <div className="animate-content-in space-y-6">
      <BackLink to="/surveys?view=campaigns">Campaigns</BackLink>
      {isPending && <p className="text-sm text-ink-soft">Loading…</p>}
      {isClosed && <ErrorNote message={CAMPAIGN_WORDS.closed} />}
      {error && !isClosed && <LoadFailure message={failureOf(error, 'This campaign could not be loaded. Try again shortly.', CAMPAIGN_WORDS).message} retry={refetch} busy={isFetching} />}
      {data && !isClosed && <Details campaign={data} />}
    </div>
  )
}

type Step = 'open' | 'close' | 'delete'

function Details({ campaign }: Readonly<{ campaign: Campaign }>) {
  const navigate = useNavigate()
  const canManage = useSurveysAccess().canChange(campaign)
  const isDraft = campaign.status === 'draft'
  const audience = useAudience(campaign.id, canManage && isDraft)
  const { form, open, close, remove } = useCampaignMutations()
  const [step, setStep] = useState<Step | null>(null)
  const [isEditing, setIsEditing] = useState(false)
  const people = audience.data?.eligible_count
  const isTooSmall = campaign.mode === 'anonymous' && people !== undefined && people < campaign.min_k_anonymity

  const asking = () => {
    if (step === 'open') return confirmOpen(campaign, people ?? 0, formatDate(campaign.closes_on))
    if (step === 'close') return confirmClose(campaign)
    return step === 'delete' ? confirmDelete(campaign) : null
  }
  const confirm = () => {
    const done = () => setStep(null)
    if (step === 'open') open(campaign, done)
    else if (step === 'close') close(campaign, done)
    else remove(campaign, () => void navigate('/surveys?view=campaigns', { replace: true }))
  }

  const facts: [string, string][] = [
    ['Survey', `${campaign.instrument_code}, version ${campaign.template_version}`],
    ['Answers', modeLabels[campaign.mode]],
    ['Last day to answer', formatDate(campaign.closes_on)],
    isDraft ? ['Would go to', people === undefined ? '…' : String(people)] : ['Answered', answeredOf(campaign)],
  ]

  return (
    <>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <h1 className="text-2xl font-bold wrap-break-word text-ink">{campaign.title}</h1>
          <StatusPill {...campaignStates[campaign.status]} />
        </div>
        {canManage && (
          <div className="flex flex-wrap gap-2">
            {isDraft && (
              <>
                <Button onClick={() => setIsEditing(true)}>Edit</Button>
                <Button onClick={() => setStep('delete')}>Delete</Button>
                <Button variant="primary" disabled={!people || isTooSmall} onClick={() => setStep('open')}>
                  Open campaign
                </Button>
              </>
            )}
            {campaign.status === 'open' && <Button onClick={() => setStep('close')}>Close campaign</Button>}
          </div>
        )}
      </div>
      <Panel title="About this campaign">
        <dl className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {facts.map(([name, value]) => (
            <div key={name}>
              <dt className="text-[0.6875rem] font-medium text-ink-soft">{name}</dt>
              <dd className="text-sm text-ink tabular-nums">{value}</dd>
            </div>
          ))}
        </dl>
        <PrivacyBadge campaign={campaign} audience={people} isExplained />
        {isDraft && people === 0 && <p className="text-sm text-ink-soft">No graduate here has an account to answer with.</p>}
        {audience.isError && <LoadFailure message="Whom it would go to could not be counted. Try again." retry={audience.refetch} busy={audience.isFetching} />}
      </Panel>
      {!isDraft && <ResultsPanel campaign={campaign} />}
      {!isDraft && campaign.mode === 'identified' && <AnswerSets campaign={campaign} />}
      {isEditing && <CampaignFormDrawer campaign={campaign} onClose={() => setIsEditing(false)} onSaved={() => setIsEditing(false)} />}
      <ConfirmActionDialog
        asking={asking()}
        form={form}
        onConfirm={confirm}
        onClose={() => {
          setStep(null)
          form.clear()
        }}
      />
      {form.modal}
    </>
  )
}
