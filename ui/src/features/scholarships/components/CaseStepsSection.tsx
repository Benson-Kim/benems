import { useState } from 'react'
import { Button } from '@/components/ui/Button'
import { Checkbox } from '@/components/ui/Toggles'
import type { ApplicationDetail } from '../api/types'
import { useApplicationMutations } from '../hooks/useApplicationMutations'
import { useAsking } from '../hooks/useAsking'
import type { ApplicationCommand } from '../model/enums'
import { MAX_REASON, reasonProblem } from '../model/validation'
import { caseCommands, withdrawalConfirmation, withdrawalConsequence } from '../model/viewModels'
import { ConfirmDialog, ErrorNote, RefusalNote, Section, TextField } from './parts'

type Step = Exclude<ApplicationCommand, 'SUBMIT'>

const steps: Record<Step, { open: string; label: string; asks: string; hint?: string; save: string }> = {
  REQUEST_INFORMATION: {
    open: 'Ask for information',
    label: 'What does the graduate need to send?',
    asks: 'what the graduate needs to send',
    hint: 'The graduate reads this on their page and can then change the application and send it again.',
    save: 'Send request',
  },
  RECORD_INFORMATION: {
    open: 'Record information received',
    label: 'What was received?',
    asks: 'what was received',
    hint: 'Kept in the case history. The application goes back to the reviewers.',
    save: 'Record information',
  },
  WITHDRAW: { open: 'Withdraw application', label: 'Why is it being withdrawn?', asks: 'why it is being withdrawn', save: 'Withdraw application' },
}

export function StepForm({ detail, step, onDone }: Readonly<{ detail: ApplicationDetail; step: Step; onDone: () => void }>) {
  const form = useApplicationMutations(detail, 'change this application')
  const [reason, setReason] = useState('')
  const [isMaterial, setIsMaterial] = useState(true)
  const { isAsking, ask, stopAsking } = useAsking(detail.version)
  const words = steps[step]

  const save = () =>
    form.move({ action: step, reason: reason.trim(), ...(step === 'RECORD_INFORMATION' ? { is_material: isMaterial } : {}) }, onDone)

  const submit = () => {
    const problem = reasonProblem(reason, words.asks)
    if (problem) {
      form.refuse(problem)
      return
    }
    if (step !== 'WITHDRAW') {
      save()
      return
    }
    form.clear()
    ask()
  }

  return (
    <form
      noValidate
      aria-label={words.open}
      className="space-y-3"
      onSubmit={(e) => {
        e.preventDefault()
        submit()
      }}
    >
      {!isAsking && <ErrorNote message={form.error} />}
      {step === 'WITHDRAW' && <RefusalNote>{withdrawalConsequence(detail.award)}</RefusalNote>}
      <TextField label={words.label} hint={words.hint} value={reason} onChange={setReason} maxLength={MAX_REASON} disabled={form.busy} />
      {step === 'RECORD_INFORMATION' && (
        <Checkbox
          label="This changes what reviewers judge, so they must recommend again"
          checked={isMaterial}
          disabled={form.busy}
          onChange={(e) => setIsMaterial(e.target.checked)}
        />
      )}
      <div className="flex justify-end gap-2">
        <Button size="sm" disabled={form.busy} onClick={onDone}>
          Cancel
        </Button>
        <Button size="sm" type="submit" variant={step === 'WITHDRAW' ? 'danger' : 'primary'} disabled={form.busy}>
          {form.busy ? 'Saving…' : words.save}
        </Button>
      </div>
      <ConfirmDialog asking={isAsking ? withdrawalConfirmation(detail) : null} form={form} onClose={stopAsking} onConfirm={save} />
      {form.modal}
    </form>
  )
}

/** Asking for information, recording it, and withdrawing: only what the application's state allows. */
export function CaseStepsSection({ detail }: Readonly<{ detail: ApplicationDetail }>) {
  const [open, setOpen] = useState<Step | null>(null)
  const commands = caseCommands(detail)
  if (commands.length === 0) return null
  const step = open && commands.includes(open) ? open : null
  return (
    <Section title="Next steps">
      {step ? (
        <StepForm key={step} detail={detail} step={step} onDone={() => setOpen(null)} />
      ) : (
        <div className="flex flex-wrap gap-2">
          {commands.map((command) => (
            <Button key={command} size="sm" onClick={() => setOpen(command)}>
              {steps[command].open}
            </Button>
          ))}
        </div>
      )}
    </Section>
  )
}
