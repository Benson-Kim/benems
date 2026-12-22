import { useId, useState, type SubmitEvent } from 'react'
import { StaleSaveNotice } from '@/components/ui/StaleSaveNotice'
import { inputClass, labelClass } from '@/lib/formStyles'
import type { FieldDisplay, FieldLabels } from '@/lib/staleSave'
import { label } from '@/lib/missions'
import {
  amountText,
  budgetCategories,
  budgetKey,
  currencies,
  formatMoney,
  recordKinds,
  saveLine,
  saveRecord,
  toMinor,
  type BudgetLine,
  type FinancialRecord,
  type LineInput,
  type RecordInput,
} from '@/lib/eventBudgets'
import { Choice, Field, FormAlert, Panel } from './moneyForm'
import { MoneyField } from '@/components/ui/MoneyField'
import { Segmented } from '@/components/ui/Segmented'
import { useMoneySave } from './useMoneySave'
import { formatAmount } from '@/lib/masks'
import { DateField } from '@/components/ui/DateField'
import { Select } from '@/components/ui/Select'
import { formatDate, localTodayIso } from '@/lib/dates'

type LineValues = { category: LineInput['category']; description: string; currency: LineInput['currency']; planned: string }

const lineValuesOf = (l: BudgetLine): LineValues => ({ category: l.category, description: l.description, currency: l.currency, planned: formatAmount(amountText(l.plannedMinor)) })
const lineLabels = { category: 'Category', description: 'Description', currency: 'Currency', planned: 'Planned amount' } satisfies FieldLabels<LineValues>
const lineDisplay: FieldDisplay<LineValues> = { category: label }

export function BudgetLinePanel({ eventId, line, onClose, onSaved }: { eventId: string; line?: BudgetLine; onClose: () => void; onSaved: () => void }) {
  const formId = useId()
  const [values, setValues] = useState<LineValues>(() => (line ? lineValuesOf(line) : { category: 'TRAVEL', description: '', currency: 'KES', planned: '' }))
  const { error, setError, conflict, save } = useMoneySave<BudgetLine, LineInput>(budgetKey(eventId), line, (input, base) => saveLine(eventId, input, base), onSaved)
  const fieldsLocked =
    save.isPending ||
    (conflict.stale !== null && (conflict.stale.current === null || Boolean(conflict.stale.current.archivedAt)))
  const set = <K extends keyof LineValues>(key: K) => (value: LineValues[K]) => {
    setValues((v) => ({ ...v, [key]: value }))
    if (error) setError(null)
  }
  const parsedPlanned = toMinor(values.planned)
  const plannedInvalid = error !== null && (parsedPlanned === null || parsedPlanned <= 0)

  const send = (base?: BudgetLine): boolean => {
    if (save.isInFlight()) return false
    const plannedMinor = toMinor(values.planned)
    if (plannedMinor === null) {
      setError('Enter the planned amount as a number, with at most two decimals.')
      return false
    }
    setError(null)
    save.mutate({ input: { category: values.category, description: values.description.trim(), currency: values.currency, plannedMinor }, base })
    return true
  }

  const normalizedMine: LineValues = {
    ...values,
    planned: parsedPlanned !== null ? formatAmount(amountText(parsedPlanned)) : values.planned,
  }
  const submit = (e: SubmitEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (save.isInFlight() || conflict.stale !== null) return
    send(conflict.base)
  }

  return (
    <Panel id={formId} title={conflict.base ? `Edit ${conflict.base.id}` : 'New budget line'} onClose={onClose} pending={save.isPending} isInFlight={save.isInFlight} blocked={conflict.stale !== null}>
      <form id={formId} noValidate onSubmit={submit} className="space-y-4">
        <FormAlert error={error} />
        {conflict.stale && (
          <StaleSaveNotice
            mine={normalizedMine}
            current={conflict.stale.current}
            valuesOf={lineValuesOf}
            labels={lineLabels}
            display={lineDisplay}
            busy={save.isPending}
            onLoadLatest={() => {
              setError(null)
              conflict.loadLatest((current) => setValues(lineValuesOf(current)))
            }}
            onOverwrite={() => conflict.overwrite(send)}
            onClose={() => { if (!save.isInFlight()) onClose() }}
          />
        )}
        <fieldset disabled={fieldsLocked} className="space-y-4">
          <Field label={lineLabels.category}>
            <Choice value={values.category} options={budgetCategories} onChange={set('category')} />
          </Field>
          <Field label={lineLabels.description}>
            <input className={inputClass} value={values.description} onChange={(e) => set('description')(e.target.value)} autoFocus />
          </Field>
          <MoneyField
            label={lineLabels.planned}
            currency={values.currency}
            currencies={currencies}
            onCurrency={set('currency')}
            amount={values.planned}
            onAmount={set('planned')}
            invalid={plannedInvalid}
            disabled={fieldsLocked}
          />
        </fieldset>
      </form>
    </Panel>
  )
}

type RecordValues = Omit<RecordInput, 'amountMinor' | 'lineId'> & { lineId: string; amount: string }

const recordValuesOf = (r: FinancialRecord): RecordValues => ({
  kind: r.kind,
  lineId: r.lineId ?? '',
  description: r.description,
  counterparty: r.counterparty,
  reference: r.reference,
  currency: r.currency,
  amount: formatAmount(amountText(r.amountMinor)),
  occurredOn: r.occurredOn,
})

const recordLabels = {
  kind: 'Kind',
  lineId: 'Budget line',
  description: 'Description',
  counterparty: 'Paid to or received from',
  reference: 'Receipt or invoice reference',
  currency: 'Currency',
  amount: 'Amount',
  occurredOn: 'Date',
} satisfies FieldLabels<RecordValues>

export function FinancialRecordPanel({
  eventId,
  lines,
  record,
  onClose,
  onSaved,
}: {
  eventId: string
  lines: readonly BudgetLine[]
  record?: FinancialRecord
  onClose: () => void
  onSaved: () => void
}) {
  const formId = useId()
  const blank: RecordValues = { kind: 'EXPENSE', lineId: '', description: '', counterparty: '', reference: '', currency: 'KES', amount: '', occurredOn: '' }
  const [values, setValues] = useState<RecordValues>(() => (record ? recordValuesOf(record) : blank))
  const { error, setError, conflict, save } = useMoneySave<FinancialRecord, RecordInput>(budgetKey(eventId), record, (input, base) => saveRecord(eventId, input, base), onSaved)
  const fieldsLocked =
    save.isPending ||
    (conflict.stale !== null && (conflict.stale.current === null || Boolean(conflict.stale.current.archivedAt)))
  const set = <K extends keyof RecordValues>(key: K) => (value: RecordValues[K]) => {
    setValues((v) => ({ ...v, [key]: value }))
    if (error) setError(null)
  }
  const parsedAmount = toMinor(values.amount)
  const amountInvalid = error !== null && (parsedAmount === null || parsedAmount <= 0)
  const open = lines.filter((l) => !l.archivedAt)
  const lineName = (id: string) => {
    if (!id) return 'Not charged to a line'
    const line = lines.find((l) => l.id === id)
    return line ? `${line.description} (${formatMoney(line.plannedMinor, line.currency)})` : id
  }
  const display: FieldDisplay<RecordValues> = { kind: label, lineId: lineName, occurredOn: formatDate }

  const send = (base?: FinancialRecord): boolean => {
    if (save.isInFlight()) return false
    const amountMinor = toMinor(values.amount)
    if (amountMinor === null) {
      setError('Enter the amount as a number, with at most two decimals.')
      return false
    }
    setError(null)
    const input: RecordInput = {
      kind: values.kind,
      lineId: values.lineId || null,
      description: values.description.trim(),
      counterparty: values.counterparty.trim(),
      reference: values.reference.trim(),
      currency: values.currency,
      amountMinor,
      occurredOn: values.occurredOn,
    }
    save.mutate({ input, base })
    return true
  }

  const normalizedMine: RecordValues = {
    ...values,
    lineId: values.kind === 'EXPENSE' ? values.lineId : '',
    amount: parsedAmount !== null ? formatAmount(amountText(parsedAmount)) : values.amount,
  }
  const submit = (e: SubmitEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (save.isInFlight() || conflict.stale !== null) return
    send(conflict.base)
  }

  return (
    <Panel id={formId} title={conflict.base ? `Edit ${conflict.base.id}` : 'New financial record'} onClose={onClose} pending={save.isPending} isInFlight={save.isInFlight} blocked={conflict.stale !== null}>
      <form id={formId} noValidate onSubmit={submit} className="space-y-4">
        <FormAlert error={error} />
        {conflict.stale && (
          <StaleSaveNotice
            mine={normalizedMine}
            current={conflict.stale.current}
            valuesOf={recordValuesOf}
            labels={recordLabels}
            display={display}
            busy={save.isPending}
            onLoadLatest={() => {
              setError(null)
              conflict.loadLatest((current) => setValues(recordValuesOf(current)))
            }}
            onOverwrite={() => conflict.overwrite(send)}
            onClose={() => { if (!save.isInFlight()) onClose() }}
          />
        )}
        <fieldset disabled={fieldsLocked} className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-2">
            <Segmented
              label={recordLabels.kind}
              size="field"
              value={values.kind}
              options={recordKinds}
              optionLabel={label}
              disabled={fieldsLocked}
              onChange={(kind) => {
                setValues((v) => ({ ...v, kind, lineId: kind === 'EXPENSE' ? v.lineId : '' }))
                if (error) setError(null)
              }}
            />
            <div className="space-y-1.5">
              <label htmlFor={`${formId}-occurred-on`} className={labelClass}>
                {recordLabels.occurredOn}
              </label>
              <DateField
                id={`${formId}-occurred-on`}
                value={values.occurredOn}
                max={localTodayIso()}
                disabled={fieldsLocked}
                onChange={set('occurredOn')}
              />
            </div>
          </div>
          {values.kind === 'EXPENSE' && (
            <Field label={recordLabels.lineId}>
              <Select
                value={values.lineId}
                onChange={(lineId) => {
                  const line = open.find((l) => l.id === lineId)
                  setValues((v) => ({ ...v, lineId, currency: line?.currency ?? v.currency }))
                }}
              >
                <option value="">Not charged to a line</option>
                {values.lineId && !open.some((l) => l.id === values.lineId) && <option value={values.lineId}>{lineName(values.lineId)}</option>}
                {open.map((l) => (
                  <option key={l.id} value={l.id}>
                    {lineName(l.id)}
                  </option>
                ))}
              </Select>
            </Field>
          )}
          <Field label={recordLabels.description}>
            <input className={inputClass} value={values.description} onChange={(e) => set('description')(e.target.value)} autoFocus />
          </Field>
          <Field label={recordLabels.counterparty}>
            <input className={inputClass} value={values.counterparty} onChange={(e) => set('counterparty')(e.target.value)} />
          </Field>
          <Field label={recordLabels.reference}>
            <input className={inputClass} value={values.reference} onChange={(e) => set('reference')(e.target.value)} />
          </Field>
          <MoneyField
            label={recordLabels.amount}
            currency={values.currency}
            currencies={currencies}
            onCurrency={set('currency')}
            amount={values.amount}
            onAmount={set('amount')}
            invalid={amountInvalid}
            disabled={fieldsLocked}
          />
        </fieldset>
      </form>
    </Panel>
  )
}
