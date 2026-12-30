import { useId, useState } from 'react'
import { Button } from '@/components/ui/Button'
import { Select } from '@/components/ui/Select'
import { DateField } from '@/components/ui/DateField'
import { StatusPill } from '@/components/ui/StatusPill'
import { isServerApiMode } from '@/lib/apiMode'
import { formatDate } from '@/lib/dates'
import { inputClass, labelClass } from '@/lib/formStyles'
import type { CycleInput, ScholarshipCycle } from '../api/types'
import { useAsking } from '../hooks/useAsking'
import { useCycleMutations, useScholarshipCycles } from '../hooks/useScholarshipCycles'
import { checklistLabel, cycleStates, SCORE_VISIBILITIES, type CycleCommand, type ScoreVisibility } from '../model/enums'
import { scoreVisibilities } from '../model/rubricWords'
import { checklistKeysOf, cycleProblem, MAX_CYCLE_LABEL, MAX_REVIEWS_NEEDED } from '../model/validation'
import { cycleConfirmation } from '../model/viewModels'
import { ConfirmDialog, ErrorNote, LoadFailure, LoadMore, TextField } from './parts'
import { WritingPanel } from './WritingPanel'

const windowOf = (cycle: ScholarshipCycle) =>
  `${cycle.opens_on ? formatDate(cycle.opens_on) : 'No opening date'} to ${cycle.closes_on ? formatDate(cycle.closes_on) : 'no closing date'}`

interface CycleFields {
  label: string
  opensOn: string
  closesOn: string
  reviews: string
  visibility: ScoreVisibility
  checklist: string
}

const fieldsOf = (cycle: ScholarshipCycle | null): CycleFields => ({
  label: cycle?.label ?? '',
  opensOn: cycle?.opens_on ?? '',
  closesOn: cycle?.closes_on ?? '',
  reviews: String(cycle?.min_required_reviews ?? 1),
  visibility: cycle?.score_visibility_policy ?? 'blind_until_recommendation_submitted',
  checklist: (cycle?.required_checklist_keys ?? []).map(checklistLabel).join('\n'),
})

export function CycleForm({ cycle, onDone }: Readonly<{ cycle: ScholarshipCycle | null; onDone: () => void }>) {
  const form = useCycleMutations()
  const id = useId()
  // Only what this person touched is kept over a reload, so a colleague's change to the rest is never undone.
  const [draft, setDraft] = useState<Partial<CycleFields>>({})
  const set = (change: Partial<CycleFields>) => setDraft((draft) => ({ ...draft, ...change }))
  const { label, opensOn, closesOn, reviews, visibility, checklist } = { ...fieldsOf(cycle), ...draft }
  /** Applications already started were promised these rules. */
  const rulesAreFixed = cycle !== null && cycle.state !== 'DRAFT'

  const submit = () => {
    const input: CycleInput = {
      label: label.trim(),
      opens_on: opensOn || null,
      closes_on: closesOn || null,
      min_required_reviews: Number(reviews),
      required_checklist_keys: rulesAreFixed ? cycle.required_checklist_keys : checklistKeysOf(checklist),
      score_visibility_policy: visibility,
    }
    const problem = cycleProblem(input)
    if (problem) {
      form.refuse(problem)
      return
    }
    if (!cycle) form.create(input, onDone)
    else if (rulesAreFixed) form.update(cycle, { label: input.label, opens_on: input.opens_on, closes_on: input.closes_on }, onDone)
    else form.update(cycle, input, onDone)
  }

  return (
    <form
      noValidate
      aria-label={cycle ? `Change ${cycle.label}` : 'New cycle'}
      className="space-y-4 rounded-lg border border-line p-4"
      onSubmit={(e) => {
        e.preventDefault()
        submit()
      }}
    >
      <ErrorNote message={form.error} />
      <div className="space-y-1.5">
        <label htmlFor={`${id}-label`} className={labelClass}>
          Name
        </label>
        <input
          id={`${id}-label`}
          className={inputClass}
          value={label}
          maxLength={MAX_CYCLE_LABEL}
          placeholder="For example, PSS 2026"
          onChange={(e) => set({ label: e.target.value })}
        />
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="space-y-1.5">
          <label htmlFor={`${id}-opens`} className={labelClass}>
            Opens on
          </label>
          <DateField id={`${id}-opens`} label="Opens on" value={opensOn} onChange={(opensOn) => set({ opensOn })} />
        </div>
        <div className="space-y-1.5">
          <label htmlFor={`${id}-closes`} className={labelClass}>
            Closes on
          </label>
          <DateField id={`${id}-closes`} label="Closes on" value={closesOn} onChange={(closesOn) => set({ closesOn })} min={opensOn || undefined} />
        </div>
      </div>
      {rulesAreFixed ? (
        <p className="text-sm text-ink-soft">The number of recommendations, who sees scores and the checklist are fixed once a cycle has opened.</p>
      ) : (
        <>
          <div className="space-y-1.5">
            <label htmlFor={`${id}-reviews`} className={labelClass}>
              Recommendations needed before a decision
            </label>
            <input
              id={`${id}-reviews`}
              type="number"
              min={1}
              max={MAX_REVIEWS_NEEDED}
              className={inputClass}
              value={reviews}
              onChange={(e) => set({ reviews: e.target.value })}
            />
          </div>
          <div className="space-y-1.5">
            <label htmlFor={`${id}-visibility`} className={labelClass}>
              When reviewers see scores
            </label>
            <Select id={`${id}-visibility`} value={visibility} onChange={(visibility) => set({ visibility: visibility as ScoreVisibility })}>
              {SCORE_VISIBILITIES.map((one) => (
                <option key={one} value={one}>
                  {scoreVisibilities[one].label}
                </option>
              ))}
            </Select>
            <p className="text-xs text-ink-soft">{scoreVisibilities[visibility].means}</p>
          </div>
          <TextField
            label="Required checklist items"
            hint="One on each line, for example Fee statement."
            value={checklist}
            onChange={(checklist) => set({ checklist })}
            maxLength={1000}
            rows={4}
          />
        </>
      )}
      <div className="flex justify-end gap-2">
        <Button disabled={form.busy} onClick={onDone}>
          Cancel
        </Button>
        <Button type="submit" variant="primary" disabled={form.busy}>
          {form.busy ? 'Saving…' : 'Save cycle'}
        </Button>
      </div>
      {form.modal}
    </form>
  )
}

interface RowProps {
  cycle: ScholarshipCycle
  onEdit: () => void
  onRules: () => void
}

function CycleRow({ cycle, onEdit, onRules }: Readonly<RowProps>) {
  const form = useCycleMutations()
  const { isAsking, ask, stopAsking } = useAsking(cycle.version)
  const command: CycleCommand = cycle.state === 'OPEN' ? 'CLOSE' : 'OPEN'
  const verb = { DRAFT: 'Open', OPEN: 'Close', CLOSED: 'Reopen' }[cycle.state]
  // A cycle first opens from its rules, by someone who did not write them. The demo keeps no rules.
  const opensFromRules = isServerApiMode && cycle.state === 'DRAFT'
  const rulesLabel = opensFromRules ? 'Rules and opening' : 'Scoring rules'
  return (
    <li className="space-y-2 rounded-lg border border-line p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-semibold text-ink">{cycle.label}</h3>
        <StatusPill label={cycleStates[cycle.state].label} tone={cycleStates[cycle.state].tone} />
      </div>
      <p className="text-xs text-ink-soft">{windowOf(cycle)}</p>
      <p className="text-xs text-ink-soft">
        Recommendations needed: {cycle.min_required_reviews}. Checklist:{' '}
        {cycle.required_checklist_keys.length > 0 ? cycle.required_checklist_keys.map(checklistLabel).join(', ') : 'none'}.
      </p>
      {!isAsking && <ErrorNote message={form.error} />}
      <div className="flex justify-end gap-2">
        <Button size="sm" aria-label={`Change ${cycle.label}`} onClick={onEdit}>
          Change
        </Button>
        {isServerApiMode && (
          <Button size="sm" variant={opensFromRules ? 'primary' : 'secondary'} aria-label={`${rulesLabel}: ${cycle.label}`} onClick={onRules}>
            {rulesLabel}
          </Button>
        )}
        {!opensFromRules && (
          <Button
            size="sm"
            aria-label={`${verb} ${cycle.label}`}
            onClick={() => {
              form.clear()
              ask()
            }}
          >
            {verb}
          </Button>
        )}
      </div>
      <ConfirmDialog
        asking={isAsking ? cycleConfirmation(command, cycle) : null}
        form={form}
        onClose={stopAsking}
        onConfirm={() => form.move(cycle, command, stopAsking)}
      />
      {form.modal}
    </li>
  )
}

export function CycleManagement({ onRules }: Readonly<{ onRules: (cycleId: string) => void }>) {
  const { list, cycles } = useScholarshipCycles()
  const [editing, setEditing] = useState<string | null>(null)
  const close = () => setEditing(null)
  if (list.isError) return <LoadFailure message="Cycles could not be loaded." retry={list.refetch} busy={list.isFetching} />
  if (list.isPending) return <p className="text-sm text-ink-soft">Loading cycles…</p>
  return (
    <div className="space-y-4">
      {editing === 'new' ? (
        <CycleForm cycle={null} onDone={close} />
      ) : (
        <Button variant="primary" onClick={() => setEditing('new')}>
          New cycle
        </Button>
      )}
      {cycles.length === 0 && <p className="text-sm text-ink-soft">There are no scholarship cycles yet.</p>}
      <ul className="space-y-3">
        {cycles.map((cycle) =>
          editing === cycle.id ? (
            <li key={cycle.id}>
              <CycleForm cycle={cycle} onDone={close} />
            </li>
          ) : (
            <CycleRow key={cycle.id} cycle={cycle} onEdit={() => setEditing(cycle.id)} onRules={() => onRules(cycle.id)} />
          ),
        )}
      </ul>
      <LoadMore list={list} what="cycles" />
    </div>
  )
}

export function CycleManagementPanel({ onClose, onRules }: Readonly<{ onClose: () => void; onRules: (cycleId: string) => void }>) {
  return (
    <WritingPanel
      onClose={onClose}
      title="Scholarship cycles"
      subtitle="When applications can be sent, and what each one needs before a decision."
      width="max-w-xl"
    >
      <CycleManagement onRules={onRules} />
    </WritingPanel>
  )
}
