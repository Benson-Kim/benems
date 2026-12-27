import { useId, useState, type SubmitEvent } from 'react'
import { Button } from '@/components/ui/Button'
import { DateField } from '@/components/ui/DateField'
import { Select } from '@/components/ui/Select'
import { SidePanel } from '@/components/ui/SidePanel'
import { RadioGroup } from '@/components/ui/Toggles'
import { addDays, orgTodayIso } from '@/lib/dates'
import { changesOf } from '@/lib/records/drafts'
import type { Campaign, CampaignTerms, Scope } from '../api/types'
import { useInstruments } from '../hooks/queries'
import { useChosenPlace } from '../hooks/useChosenPlace'
import { useCampaignMutations } from '../hooks/useSurveysWrite'
import { CAMPAIGN_MODES, LIMITS, modeLabels } from '../model/enums'
import { ErrorNote, Field, LoadMore, TextField, WholeNumberField } from './parts'
import { PlaceSelect } from './PlaceSelect'

interface Props {
  /** Null adds a new campaign. */
  campaign: Campaign | null
  onClose: () => void
  onSaved: (saved: Campaign) => void
}

const DEFAULT_DAYS = 14

const termsOf = (campaign: Campaign | null): CampaignTerms => ({
  title: campaign?.title ?? '',
  mode: campaign?.mode ?? 'identified',
  min_k_anonymity: campaign?.min_k_anonymity ?? LIMITS.smallestGroup,
  closes_on: campaign?.closes_on ?? addDays(orgTodayIso(), DEFAULT_DAYS),
})

export function CampaignFormDrawer({ campaign, onClose, onSaved }: Readonly<Props>) {
  const formId = useId()
  const { form, create, update } = useCampaignMutations()
  const [started] = useState(() => termsOf(campaign))
  const [terms, setTerms] = useState(started)
  const [version, setVersion] = useState('')
  const [chosen, setChosen] = useState<Scope | null>(null)
  const place = useChosenPlace(chosen, true)
  const { list, rows } = useInstruments(!campaign)
  const published = rows.flatMap((survey) => survey.versions.filter(({ status }) => status === 'published').map((one) => ({ survey, one })))
  const set = (change: Partial<CampaignTerms>) => setTerms((current) => ({ ...current, ...change }))

  const problem = () => {
    if (!terms.title.trim()) return 'Give the campaign a title.'
    if (!terms.closes_on) return 'Choose the last day.'
    if (terms.mode === 'anonymous' && terms.min_k_anonymity < LIMITS.smallestGroup) return `Anonymous results need groups of at least ${LIMITS.smallestGroup}.`
    return null
  }

  const submit = (e: SubmitEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (form.busy) return
    const wrong = problem()
    if (wrong) return form.refuse(wrong)
    const input = { ...terms, title: terms.title.trim() }
    if (campaign) {
      const changes = changesOf(started, input)
      return Object.keys(changes).length ? update(campaign, changes, onSaved) : onClose()
    }
    const picked = published.find(({ one }) => one.id === version)
    if (!picked) return form.refuse('Choose the survey to send.')
    if (!place) return form.refuse('Choose where the campaign belongs.')
    create({ ...input, ...place, instrument_id: picked.survey.id, template_version: picked.one.template_version }, onSaved)
  }

  return (
    <SidePanel
      open
      onClose={() => !form.busy && onClose()}
      title={campaign ? 'Edit campaign' : 'New campaign'}
      subtitle="Nothing is sent until you open it."
      footer={
        <>
          <Button disabled={form.busy} onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" form={formId} variant="primary" disabled={form.busy}>
            {form.busy ? 'Saving…' : 'Save'}
          </Button>
        </>
      }
    >
      <form id={formId} noValidate onSubmit={submit} className="space-y-4">
        <ErrorNote message={form.error} />
        {!campaign && (
          <>
            <Field label="Survey">
              <Select value={version} searchable disabled={form.busy} placeholder={list.isPending ? 'Loading…' : 'Choose a published survey'} onChange={setVersion}>
                {published.map(({ survey, one }) => (
                  <option key={one.id} value={one.id}>
                    {`${one.title}, version ${one.template_version} (${survey.code})`}
                  </option>
                ))}
              </Select>
            </Field>
            <LoadMore list={list} what="surveys" />
            <PlaceSelect toSendTo value={place} disabled={form.busy} onChange={setChosen} />
            <p className="text-xs text-ink-soft">A campaign goes to every current graduate of the place it belongs to.</p>
          </>
        )}
        <TextField label="Title, as people answering see it" value={terms.title} maxLength={LIMITS.title} disabled={form.busy} onChange={(title) => set({ title })} />
        <Field label="Last day to answer">
          <DateField value={terms.closes_on} min={orgTodayIso()} disabled={form.busy} onChange={(closes_on) => set({ closes_on })} />
        </Field>
        <RadioGroup name={`${formId}-mode`} legend="How answers are kept" options={CAMPAIGN_MODES} optionLabel={(mode) => modeLabels[mode]} value={terms.mode} disabled={form.busy} onChange={(mode) => set({ mode })} />
        {terms.mode === 'anonymous' && (
          <div className="space-y-4 rounded-lg bg-surface-muted p-4">
            <WholeNumberField label="Smallest group a figure may stand for" value={terms.min_k_anonymity} disabled={form.busy} onChange={(min_k_anonymity) => set({ min_k_anonymity })} />
            <p className="text-xs text-ink-soft">What people write themselves, or a file they send, can give them away. An anonymous campaign needs a survey that asks for neither, and belongs to a school or to the whole organization.</p>
            <p className="text-xs text-ink-soft">Its results give figures for a follow-up question only when that is shown for one option of one question. Any other follow-up is hidden, so ask it of everybody if you need its figures.</p>
          </div>
        )}
      </form>
      {form.modal}
    </SidePanel>
  )
}
