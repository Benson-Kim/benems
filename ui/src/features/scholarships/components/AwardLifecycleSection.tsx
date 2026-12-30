import { useId, useState } from 'react'
import { Button } from '@/components/ui/Button'
import { DateField } from '@/components/ui/DateField'
import { MoneyField } from '@/components/ui/MoneyField'
import { StatusPill } from '@/components/ui/StatusPill'
import { formatDate, formatDateTime } from '@/lib/dates'
import { labelClass } from '@/lib/formStyles'
import { formatAmount } from '@/lib/masks'
import type { ApplicationDetail, AwardDetail } from '../api/types'
import { useApplicationMutations } from '../hooks/useApplicationMutations'
import { useAsking } from '../hooks/useAsking'
import { awardActions, awardStates, CURRENCIES, type AwardCommand } from '../model/enums'
import { awardFormProblem, awardTermsOf, changedTerms, firstProblem, isCurrency, MAX_LONG_TEXT, MAX_REASON, reasonProblem, type AwardForm } from '../model/validation'
import { amountIsFixed, awardAmount, awardCommands, awardConfirmations, canCreateAward, isLiveAward, missingForActivation, newAwardConfirmation } from '../model/viewModels'
import { ConfirmDialog, ErrorNote, RefusalNote, Section, TextField } from './parts'

const emptyForm: AwardForm = { startsOn: '', endsOn: '', currency: 'KES', amount: '', conditions: '' }

const formOf = (award: AwardDetail): AwardForm => ({
  startsOn: award.starts_on ?? '',
  endsOn: award.ends_on ?? '',
  currency: isCurrency(award.currency) ? award.currency : 'KES',
  amount: award.amount_minor === null ? '' : formatAmount((award.amount_minor / 100).toFixed(2)),
  conditions: award.conditions,
})

interface FieldsProps {
  value: AwardForm
  onChange: (change: Partial<AwardForm>) => void
  disabled: boolean
  isAmountFixed: boolean
}

function TermsFields({ value, onChange: set, disabled, isAmountFixed }: Readonly<FieldsProps>) {
  const id = useId()
  return (
    <>
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="space-y-1.5">
          <label htmlFor={`${id}-start`} className={labelClass}>
            Starts on
          </label>
          <DateField id={`${id}-start`} label="Starts on" value={value.startsOn} disabled={disabled} onChange={(startsOn) => set({ startsOn })} />
        </div>
        <div className="space-y-1.5">
          <label htmlFor={`${id}-end`} className={labelClass}>
            Ends on
          </label>
          <DateField
            id={`${id}-end`}
            label="Ends on"
            value={value.endsOn}
            min={value.startsOn || undefined}
            disabled={disabled}
            onChange={(endsOn) => set({ endsOn })}
          />
        </div>
      </div>
      <MoneyField
        label="Amount"
        currency={value.currency}
        currencies={CURRENCIES}
        onCurrency={(currency) => set({ currency })}
        amount={value.amount}
        onAmount={(amount) => set({ amount })}
        disabled={disabled || isAmountFixed}
      />
      {isAmountFixed && <p className="text-xs text-ink-soft">The amount is fixed because this award has been active.</p>}
      <TextField
        label="Conditions"
        hint="The graduate reads these on their awards page."
        value={value.conditions}
        onChange={(conditions) => set({ conditions })}
        maxLength={MAX_LONG_TEXT}
        disabled={disabled}
      />
    </>
  )
}

export function CreateAwardForm({ detail }: Readonly<{ detail: ApplicationDetail }>) {
  const form = useApplicationMutations(detail, 'create a scholarship award')
  const [terms, setTerms] = useState(emptyForm)
  const [reason, setReason] = useState('')
  const { isAsking, ask, stopAsking } = useAsking(detail.version)
  const submit = () => {
    const problem = firstProblem(awardFormProblem(terms), reasonProblem(reason))
    if (problem) {
      form.refuse(problem)
      return
    }
    form.clear()
    ask()
  }
  return (
    <form
      noValidate
      aria-label="Create an award"
      className="space-y-3"
      onSubmit={(e) => {
        e.preventDefault()
        submit()
      }}
    >
      {!isAsking && <ErrorNote message={form.error} />}
      <TermsFields value={terms} onChange={(change) => setTerms((terms) => ({ ...terms, ...change }))} disabled={form.busy} isAmountFixed={false} />
      <p className="text-xs text-ink-soft">Dates and conditions can be added later, but the award cannot be activated without them.</p>
      <TextField label="Reason" hint="Kept in the award's history for staff." value={reason} onChange={setReason} maxLength={MAX_REASON} rows={2} disabled={form.busy} />
      <div className="flex justify-end">
        <Button type="submit" variant="primary" disabled={form.busy}>
          Create award
        </Button>
      </div>
      <ConfirmDialog
        asking={isAsking ? newAwardConfirmation(detail.graduate_name) : null}
        form={form}
        onClose={stopAsking}
        onConfirm={() => form.createAward(awardTermsOf(terms), reason.trim(), stopAsking)}
      />
      {form.modal}
    </form>
  )
}

export function EditTermsForm({ detail, award, onDone }: Readonly<{ detail: ApplicationDetail; award: AwardDetail; onDone: () => void }>) {
  const form = useApplicationMutations(detail, 'change a scholarship award')
  // Only what this person touched is kept over a reload, so a colleague's change to the rest is never undone.
  const [draft, setDraft] = useState<Partial<AwardForm>>({})
  const terms = { ...formOf(award), ...draft }
  const submit = () => {
    const next = awardTermsOf(terms)
    const missing = award.activated_at ? missingForActivation(next) : []
    const problem =
      awardFormProblem(terms) ?? (missing.length > 0 ? `An award that has been active keeps its dates and conditions. Add ${missing.join(', ')}.` : null)
    if (problem) {
      form.refuse(problem)
      return
    }
    const changes = changedTerms(award, next)
    if (Object.keys(changes).length === 0) onDone()
    else form.updateAward(award, changes, onDone)
  }
  return (
    <form
      noValidate
      aria-label="Change the award"
      className="space-y-3"
      onSubmit={(e) => {
        e.preventDefault()
        submit()
      }}
    >
      <ErrorNote message={form.error} />
      <TermsFields value={terms} onChange={(change) => setDraft((draft) => ({ ...draft, ...change }))} disabled={form.busy} isAmountFixed={amountIsFixed(award)} />
      <div className="flex justify-end gap-2">
        <Button disabled={form.busy} onClick={onDone}>
          Cancel
        </Button>
        <Button type="submit" variant="primary" disabled={form.busy}>
          {form.busy ? 'Saving…' : 'Save award'}
        </Button>
      </div>
      {form.modal}
    </form>
  )
}

const stepLabels: Record<AwardCommand, string> = { ACTIVATE: 'Activate', HOLD: 'Put on hold', RESUME: 'Resume', COMPLETE: 'Complete', CANCEL: 'Cancel award' }

function AwardSteps({ detail, award }: Readonly<{ detail: ApplicationDetail; award: AwardDetail }>) {
  const form = useApplicationMutations(detail, 'change a scholarship award')
  const [chosen, setChosen] = useState<AwardCommand | null>(null)
  const [reason, setReason] = useState('')
  const { isAsking, ask, stopAsking } = useAsking(award.version)
  const commands = awardCommands(award.state, award.hold_kind, detail.state)
  const command = chosen && commands.includes(chosen) ? chosen : null
  const missing = missingForActivation(award)
  const asking = isAsking && command ? awardConfirmations[command] : null

  const choose = (next: AwardCommand | null) => {
    form.clear()
    setChosen(next)
    setReason('')
    stopAsking()
  }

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
    <div className="space-y-3">
      <div className="flex flex-wrap gap-2">
        {commands.map((option) => (
          <Button
            key={option}
            size="sm"
            aria-pressed={command === option}
            disabled={form.busy || (option === 'ACTIVATE' && missing.length > 0)}
            onClick={() => choose(option)}
          >
            {stepLabels[option]}
          </Button>
        ))}
      </div>
      {commands.includes('ACTIVATE') && missing.length > 0 && <RefusalNote>Add {missing.join(', ')} before activating this award.</RefusalNote>}
      {asking === null && <ErrorNote message={form.error} />}
      {command && (
        <form
          noValidate
          aria-label={stepLabels[command]}
          className="space-y-3"
          onSubmit={(e) => {
            e.preventDefault()
            submit()
          }}
        >
          <TextField
            label={`Reason: ${stepLabels[command].toLowerCase()}`}
            hint="Kept in the award's history for staff. The graduate sees the change but not the reason."
            value={reason}
            onChange={setReason}
            maxLength={MAX_REASON}
            rows={2}
            disabled={form.busy}
          />
          <div className="flex justify-end gap-2">
            <Button size="sm" disabled={form.busy} onClick={() => choose(null)}>
              Go back
            </Button>
            <Button size="sm" type="submit" variant="primary" disabled={form.busy}>
              Continue
            </Button>
          </div>
        </form>
      )}
      <ConfirmDialog
        asking={asking}
        form={form}
        onClose={stopAsking}
        onConfirm={() => command && form.moveAward(award, command, reason.trim(), () => choose(null))}
      />
      {form.modal}
    </div>
  )
}

function AwardFacts({ award }: Readonly<{ award: AwardDetail }>) {
  const facts = [
    ['Starts on', award.starts_on ? formatDate(award.starts_on) : 'Not set'],
    ['Ends on', award.ends_on ? formatDate(award.ends_on) : 'Not set'],
    ['Amount', awardAmount(award)],
    ['Conditions', award.conditions || 'None recorded'],
  ] as const
  return (
    <dl className="grid gap-x-4 gap-y-2 text-sm sm:grid-cols-[8rem_1fr]">
      {facts.map(([name, value]) => (
        <div key={name} className="contents">
          <dt className="text-ink-soft">{name}</dt>
          <dd className="break-words whitespace-pre-wrap text-ink">{value}</dd>
        </div>
      ))}
    </dl>
  )
}

export function AwardLifecycleSection({ detail, award }: Readonly<{ detail: ApplicationDetail; award: AwardDetail | undefined }>) {
  const [isEditing, setIsEditing] = useState(false)
  if (canCreateAward(detail)) {
    return (
      <Section title="Award">
        <CreateAwardForm detail={detail} />
      </Section>
    )
  }
  if (!detail.award || !award) return null
  const canChange = detail.viewer.can_manage && isLiveAward(award.state)
  return (
    <Section title="Award" aside={<StatusPill label={awardStates[award.state].label} tone={awardStates[award.state].tone} />}>
      {award.hold_kind === 'RECONSIDERATION' && (
        <RefusalNote>This award is on hold while the decision is reconsidered. Approving the application again releases it.</RefusalNote>
      )}
      {canChange && isEditing ? (
        <EditTermsForm detail={detail} award={award} onDone={() => setIsEditing(false)} />
      ) : (
        <>
          <AwardFacts award={award} />
          {canChange && (
            <div className="space-y-3">
              <Button size="sm" onClick={() => setIsEditing(true)}>
                Change dates, amount or conditions
              </Button>
              <AwardSteps detail={detail} award={award} />
            </div>
          )}
        </>
      )}
      <h4 className="text-xs font-semibold text-ink-soft">Award history, newest first</h4>
      <ol className="space-y-2">
        {award.history.map((step) => (
          <li key={step.sequence} className="text-sm">
            <p className="text-ink">{awardActions[step.action]}</p>
            <p className="text-xs break-words text-ink-soft">
              {step.actor_name}, {formatDateTime(step.created_at)}
              {step.reason && ` · ${step.reason}`}
            </p>
          </li>
        ))}
      </ol>
    </Section>
  )
}
