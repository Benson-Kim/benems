import { useId, useState, type SubmitEvent } from 'react'
import { DateField } from '@/components/ui/DateField'
import { MoneyField } from '@/components/ui/MoneyField'
import { Segmented } from '@/components/ui/Segmented'
import { Select } from '@/components/ui/Select'
import { isServerApiMode } from '@/lib/apiMode'
import { orgTodayIso } from '@/lib/dates'
import { inputClass } from '@/lib/formStyles'
import { currencies, formatMoney } from '@/lib/money'
import type { BudgetLine, FinancialRecord } from '../api/types'
import type { useLineMutations, useRecordMutations } from '../hooks/useBudgetMutations'
import { useEventCeilings } from '../hooks/useCommitteeBudgets'
import { useStartedFrom } from '../hooks/useStartedFrom'
import {
  changesOf,
  lineDisplay,
  lineInput,
  lineLabels,
  lineNamer,
  lineValues,
  recordChanges,
  recordDisplay,
  recordInput,
  recordLabels,
  recordValues,
  type LineValues,
  type RecordValues,
} from '../model/drafts'
import { budgetCategories, recordKinds, wordsOf, type BudgetCategory } from '../model/enums'
import { LINE_WORDS, RECORD_WORDS } from '../model/errors'
import { lineProblem, MAX_COUNTERPARTY, MAX_REFERENCE, MAX_TEXT, recordProblem } from '../model/validation'
import { EditNotice, Field, FormPanel, LineSelect, LoadFailure } from './parts'

interface FormProps<R, M> {
  /** Held by the page, so closing and reopening a form after a lost answer retries the same save instead of adding a second row. */
  mutations: M
  isNew: boolean
  /** The row as the list has it now. Null for a new one, or once it left the list. */
  latest: R | null
  onClose: () => void
  onSaved: () => void
}

export function BudgetLineForm({ eventId, mutations, isNew, latest, onClose, onSaved }: Readonly<FormProps<BudgetLine, ReturnType<typeof useLineMutations>> & { eventId: string }>) {
  const formId = useId()
  const { form, create, update } = mutations
  const started = useStartedFrom(isNew, latest)
  const [values, setValues] = useState(() => lineValues(latest))
  const ceilings = useEventCeilings(eventId, isServerApiMode)
  const offered = ceilings.data?.filter((one) => one.currency === values.currency) ?? []
  const blocked = started.newer !== null || started.isGone
  const set = (change: Partial<LineValues>) => setValues((v) => ({ ...v, ...change }))

  const save = (row: BudgetLine | null) => {
    const input = lineInput(values)
    const problem = lineProblem(input)
    if (problem) return form.refuse(problem)
    if (!row) return create(input, onSaved)
    const changes = changesOf(lineInput(lineValues(row)), input)
    if (Object.keys(changes).length === 0) return onClose()
    update(row, changes, onSaved)
  }
  const submit = (e: SubmitEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (!form.busy && !blocked) save(started.base)
  }

  return (
    <FormPanel id={formId} title={isNew ? 'New budget line' : 'Edit budget line'} submitLabel="Save" form={form} blocked={blocked} onClose={onClose}>
      <form id={formId} noValidate onSubmit={submit} className="space-y-4">
        <EditNotice
          started={started}
          form={form}
          mine={values}
          valuesOf={lineValues}
          labels={lineLabels}
          display={lineDisplay}
          words={LINE_WORDS}
          onTakeTheirs={setValues}
          onKeepMine={save}
          onClose={onClose}
        />
        <fieldset disabled={form.busy || blocked} className="space-y-4">
          <Field label={lineLabels.category}>
            <Select value={values.category} onChange={(category) => set({ category: category as BudgetCategory })}>
              {budgetCategories.map((c) => (
                <option key={c} value={c}>
                  {wordsOf(c)}
                </option>
              ))}
            </Select>
          </Field>
          <Field label={lineLabels.description}>
            <input className={inputClass} value={values.description} maxLength={MAX_TEXT} onChange={(e) => set({ description: e.target.value })} autoFocus />
          </Field>
          <MoneyField
            label={lineLabels.planned}
            currency={values.currency}
            currencies={isNew ? currencies : [values.currency]}
            onCurrency={(currency) => set({ currency, ceilingId: '' })}
            amount={values.planned}
            onAmount={(planned) => set({ planned })}
            disabled={form.busy || blocked}
          />
          {(offered.length > 0 || values.ceilingId) && (
            <Field label={lineLabels.ceilingId} hint="Payments charged to this line also count against the committee's ceiling.">
              <Select value={values.ceilingId} onChange={(ceilingId) => set({ ceilingId })}>
                <option value="">No committee budget</option>
                {values.ceilingId && !offered.some((one) => one.id === values.ceilingId) && <option value={values.ceilingId}>The committee line chosen before</option>}
                {offered.map((one) => (
                  <option key={one.id} value={one.id}>
                    {one.committee_name}: {one.description}, {formatMoney(one.headroom_minor, one.currency)} left
                  </option>
                ))}
              </Select>
            </Field>
          )}
          {ceilings.isError && <LoadFailure message="The committees’ budgets could not be loaded." retry={ceilings.refetch} busy={ceilings.isFetching} />}
          {!isNew && (
            <p className="text-xs text-ink-soft">
              A line keeps its currency. For another currency, add a new line. In another category, the payments on this line move to its account in the general ledger.
            </p>
          )}
        </fieldset>
      </form>
    </FormPanel>
  )
}

interface RecordFormProps extends FormProps<FinancialRecord, ReturnType<typeof useRecordMutations>> {
  lines: readonly BudgetLine[]
}

export function FinancialRecordForm({ mutations, lines, isNew, latest, onClose, onSaved }: Readonly<RecordFormProps>) {
  const formId = useId()
  const { form, create, update } = mutations
  const started = useStartedFrom(isNew, latest)
  const [values, setValues] = useState(() => recordValues(latest))
  const blocked = started.newer !== null || started.isGone
  const nameOf = lineNamer(lines)
  const set = (change: Partial<RecordValues>) => setValues((v) => ({ ...v, ...change }))

  const save = (row: FinancialRecord | null) => {
    const input = recordInput(values)
    const problem = recordProblem(input, lines.find((l) => l.id === input.budget_line_id) ?? null, orgTodayIso())
    if (problem) return form.refuse(problem)
    if (!row) return create(input, onSaved)
    const changes = recordChanges(row, input)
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
      title={isNew ? 'New payment or income' : 'Edit payment or income'}
      subtitle={isNew ? 'You can attach the receipt once this is saved.' : undefined}
      submitLabel="Save"
      form={form}
      blocked={blocked}
      onClose={onClose}
    >
      <form id={formId} noValidate onSubmit={submit} className="space-y-4">
        <EditNotice
          started={started}
          form={form}
          mine={values}
          valuesOf={recordValues}
          labels={recordLabels}
          display={recordDisplay(nameOf)}
          words={RECORD_WORDS}
          onTakeTheirs={setValues}
          onKeepMine={save}
          onClose={onClose}
        />
        <fieldset disabled={form.busy || blocked} className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-2">
            <Segmented
              label={recordLabels.kind}
              size="field"
              value={values.kind}
              options={recordKinds}
              optionLabel={wordsOf}
              disabled={form.busy || blocked}
              onChange={(kind) => set({ kind, lineId: kind === 'EXPENSE' ? values.lineId : '' })}
            />
            <Field label={recordLabels.occurredOn}>
              <DateField value={values.occurredOn} max={orgTodayIso()} disabled={form.busy || blocked} onChange={(occurredOn) => set({ occurredOn })} />
            </Field>
          </div>
          {values.kind === 'EXPENSE' && (
            <Field label={recordLabels.lineId}>
              <LineSelect
                value={values.lineId}
                lines={lines}
                nameOf={nameOf}
                onChange={(lineId) => set({ lineId, currency: lines.find((l) => l.id === lineId)?.currency ?? values.currency })}
              />
            </Field>
          )}
          <Field label={recordLabels.description}>
            <input className={inputClass} value={values.description} maxLength={MAX_TEXT} onChange={(e) => set({ description: e.target.value })} autoFocus />
          </Field>
          <Field label={recordLabels.counterparty}>
            <input className={inputClass} value={values.counterparty} maxLength={MAX_COUNTERPARTY} onChange={(e) => set({ counterparty: e.target.value })} />
          </Field>
          <Field label={recordLabels.reference}>
            <input className={inputClass} value={values.reference} maxLength={MAX_REFERENCE} onChange={(e) => set({ reference: e.target.value })} />
          </Field>
          <MoneyField
            label={recordLabels.amount}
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
