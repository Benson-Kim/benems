import { useId, useState, type SubmitEvent } from 'react'
import { SearchResult } from '@/components/records/SearchResult'
import { Button } from '@/components/ui/Button'
import { MoneyField } from '@/components/ui/MoneyField'
import { SearchInput } from '@/components/ui/SearchInput'
import { Segmented } from '@/components/ui/Segmented'
import { Select } from '@/components/ui/Select'
import { RadioGroup } from '@/components/ui/Toggles'
import { inputClass } from '@/lib/formStyles'
import { formatCount } from '@/lib/masks'
import { currencies } from '@/lib/money'
import type { Allocation, BudgetLine, Choice } from '../api/types'
import { useSchoolChoices, useStudentSearch, type useAllocationMutations } from '../hooks/useAllocations'
import { useBudgetLines } from '../hooks/useEventBudget'
import { useStartedFrom } from '../hooks/useStartedFrom'
import {
  allocationChanges,
  allocationDisplay,
  allocationInput,
  allocationLabels,
  allocationValues,
  lineNamer,
  type AllocationValues,
} from '../model/drafts'
import { recipientKindLabel, recipientKinds, supportKinds, wordsOf } from '../model/enums'
import { ALLOCATION_WORDS } from '../model/errors'
import { allocationProblem, MAX_ALLOCATION_TEXT, MAX_NEED, MAX_STUDENTS_FOUND, MIN_SEARCH_LETTERS } from '../model/validation'
import { EditNotice, Field, FormPanel, LineSelect } from './parts'

const MAX_SEARCH = 100
const noLines: BudgetLine[] = []

interface ChoiceSelectProps {
  label: string
  placeholder: string
  choices: readonly Choice[]
  isLoading: boolean
  error: string | null
  value: string
  chosenName: string
  hint: string
  onChange: (choice: Choice | null) => void
}

/** Somebody already chosen stays in the list, even when the search or their record no longer offers them. */
function ChoiceSelect({ label, placeholder, choices, isLoading, error, value, chosenName, hint, onChange }: Readonly<ChoiceSelectProps>) {
  return (
    <div className="space-y-1.5">
      <Field label={label} hint={hint}>
        <Select value={value} onChange={(id) => onChange(choices.find((c) => c.id === id) ?? null)}>
          <option value="">{isLoading ? 'Loading…' : placeholder}</option>
          {value && !choices.some((c) => c.id === value) && <option value={value}>{chosenName}</option>}
          {choices.map((c) => (
            <option key={c.id} value={c.id}>
              {[c.name, c.detail].filter(Boolean).join(', ')}
            </option>
          ))}
        </Select>
      </Field>
      {error && (
        <p role="alert" className="text-xs text-danger">
          {error}
        </p>
      )}
    </div>
  )
}

interface Props {
  eventId: string
  /** Held by the page, so closing and reopening this after a lost answer retries the same save instead of adding a second draft. */
  mutations: ReturnType<typeof useAllocationMutations>
  isNew: boolean
  latest: Allocation | null
  onClose: () => void
  onSaved: () => void
}

export function AllocationForm({ eventId, mutations, isNew, latest, onClose, onSaved }: Readonly<Props>) {
  const formId = useId()
  const { form, create, update } = mutations
  const started = useStartedFrom(isNew, latest)
  const [values, setValues] = useState(() => allocationValues(latest))
  const [chosen, setChosen] = useState<Choice | null>(null)
  const students = useStudentSearch(eventId)
  const studentPrompt = !students.found ? 'Search first' : students.found.length === 0 ? 'Nobody found' : 'Choose a student or schoolchild'
  const schools = useSchoolChoices(values.recipientKind === 'SCHOOL')
  const lines = useBudgetLines(eventId, true).data?.items ?? noLines
  const blocked = started.newer !== null || started.isGone
  const nameOf = lineNamer(lines)
  const set = (change: Partial<AllocationValues>) => setValues((v) => ({ ...v, ...change }))

  const recipientName = (id: string) => {
    const known = [chosen, ...(students.found ?? []), ...(schools.data?.choices ?? [])].find((c) => c?.id === id)
    const row = [started.newer, started.base].find((a) => a?.recipient.beneficiary_id === id || a?.recipient.school_id === id)
    return known?.name ?? row?.recipient.name ?? 'Chosen earlier'
  }

  const save = (row: Allocation | null) => {
    const input = allocationInput(values)
    const line = lines.find((l) => l.id === input.budget_line_id)
    const mismatch = line && line.currency !== input.currency ? `This budget line is in ${line.currency}. Enter the amount in ${line.currency}.` : null
    const problem = allocationProblem(input) ?? mismatch
    if (problem) return form.refuse(problem)
    if (!row) return create(input, onSaved)
    const changes = allocationChanges(row, input)
    if (Object.keys(changes).length === 0) return onClose()
    update(row, changes, onSaved)
  }
  const submit = (e: SubmitEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (!form.busy && !blocked) save(started.base)
  }

  return (
    <FormPanel
      id={formId}
      title={isNew ? 'New allocation' : 'Edit allocation'}
      subtitle="Saved as a draft. Whoever drafts or changes it can neither approve it nor pay it."
      submitLabel="Save draft"
      form={form}
      blocked={blocked}
      onClose={onClose}
    >
      <form id={formId} noValidate onSubmit={submit} className="space-y-4">
        <EditNotice
          started={started}
          form={form}
          mine={values}
          valuesOf={allocationValues}
          labels={allocationLabels}
          display={allocationDisplay(recipientName, nameOf)}
          words={ALLOCATION_WORDS}
          onTakeTheirs={setValues}
          onKeepMine={save}
          onClose={onClose}
        />
        <fieldset disabled={form.busy || blocked} className="space-y-4">
          <RadioGroup
            name="recipientKind"
            legend={allocationLabels.recipientKind}
            options={recipientKinds}
            optionLabel={(kind) => recipientKindLabel[kind]}
            value={values.recipientKind}
            onChange={(recipientKind) => set({ recipientKind })}
          />
          {values.recipientKind === 'BENEFICIARY' && (
            <>
              <div className="flex items-center gap-2">
                <SearchInput
                  label="Find a student or schoolchild"
                  value={students.search}
                  placeholder="Name or whole code"
                  maxLength={MAX_SEARCH}
                  onChange={students.setSearch}
                  onEnter={students.find}
                />
                <Button disabled={students.busy} onClick={students.find}>
                  {students.busy ? 'Searching…' : 'Find'}
                </Button>
              </div>
              <SearchResult found={students.found && students.found.length} max={MAX_STUDENTS_FOUND} none="Nobody found." />
              <ChoiceSelect
                label={allocationLabels.studentId}
                placeholder={studentPrompt}
                choices={students.found ?? []}
                isLoading={students.busy}
                error={students.error}
                value={values.studentId}
                chosenName={recipientName(values.studentId)}
                hint={`Type at least ${MIN_SEARCH_LETTERS} letters of the name, or the whole code, then press Find. Only students at school or college with an active record are found.`}
                onChange={(choice) => {
                  setChosen(choice)
                  set({ studentId: choice?.id ?? '' })
                }}
              />
            </>
          )}
          {values.recipientKind === 'SCHOOL' && (
            <ChoiceSelect
              label={allocationLabels.schoolId}
              placeholder="Choose a school"
              choices={schools.data?.choices ?? []}
              isLoading={schools.isLoading}
              error={schools.error && (schools.error.message || 'This list could not be loaded.')}
              value={values.schoolId}
              chosenName={recipientName(values.schoolId)}
              hint="Count the students without naming them."
              onChange={(choice) => {
                setChosen(choice)
                set({ schoolId: choice?.id ?? '' })
              }}
            />
          )}
          {values.recipientKind === 'NEED' && (
            <Field label={allocationLabels.need}>
              <input className={inputClass} value={values.need} maxLength={MAX_NEED} onChange={(e) => set({ need: e.target.value })} />
            </Field>
          )}
          {values.recipientKind !== 'BENEFICIARY' && (
            <Field label={values.recipientKind === 'SCHOOL' ? 'Number of students' : 'Number of people'}>
              <input
                type="text"
                autoComplete="off"
                inputMode="numeric"
                className={`${inputClass} tabular-nums`}
                value={values.count}
                onChange={(e) => set({ count: formatCount(e.target.value) })}
              />
            </Field>
          )}
          <Segmented
            label={allocationLabels.supportKind}
            size="field"
            value={values.supportKind}
            options={supportKinds}
            optionLabel={wordsOf}
            disabled={form.busy || blocked}
            onChange={(supportKind) => set({ supportKind })}
          />
          <Field label={allocationLabels.description} hint={values.recipientKind === 'BENEFICIARY' ? 'Leave out names: everyone who sees this event’s finances reads this.' : undefined}>
            <input className={inputClass} value={values.description} maxLength={MAX_ALLOCATION_TEXT} onChange={(e) => set({ description: e.target.value })} />
          </Field>
          <Field label={allocationLabels.lineId}>
            <LineSelect
              value={values.lineId}
              lines={lines}
              nameOf={nameOf}
              onChange={(lineId) => set({ lineId, currency: lines.find((l) => l.id === lineId)?.currency ?? values.currency })}
            />
          </Field>
          <MoneyField
            label={allocationLabels.amount}
            currency={values.currency}
            currencies={currencies}
            onCurrency={(currency) => set({ currency })}
            amount={values.amount}
            onAmount={(amount) => set({ amount })}
            disabled={form.busy || blocked}
          />
        </fieldset>
      </form>
    </FormPanel>
  )
}
