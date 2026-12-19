import { useState, type FormEvent } from 'react'
import { StaleSaveNotice } from '@/components/ui/StaleSaveNotice'
import { inputClass } from '@/lib/formStyles'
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
import { useMoneySave } from './useMoneySave'

type LineValues = { category: LineInput['category']; description: string; currency: LineInput['currency']; planned: string }

const lineValuesOf = (l: BudgetLine): LineValues => ({ category: l.category, description: l.description, currency: l.currency, planned: amountText(l.plannedMinor) })
const lineLabels = { category: 'Category', description: 'Description', currency: 'Currency', planned: 'Planned amount' } satisfies FieldLabels<LineValues>
const lineDisplay: FieldDisplay<LineValues> = { category: label }

export function BudgetLinePanel({ eventId, line, onClose, onSaved }: { eventId: string; line?: BudgetLine; onClose: () => void; onSaved: () => void }) {
  const [values, setValues] = useState<LineValues>(() => (line ? lineValuesOf(line) : { category: 'TRAVEL', description: '', currency: 'KES', planned: '' }))
  const { error, setError, conflict, save } = useMoneySave<BudgetLine, LineInput>(budgetKey(eventId), line, (input, base) => saveLine(eventId, input, base), onSaved)
  const set = <K extends keyof LineValues>(key: K) => (value: LineValues[K]) => setValues((v) => ({ ...v, [key]: value }))

  const send = (base?: BudgetLine) => {
    const plannedMinor = toMinor(values.planned)
    if (plannedMinor === null) return setError('Enter the planned amount as a number, with at most two decimals.')
    setError(null)
    save.mutate({ input: { category: values.category, description: values.description.trim(), currency: values.currency, plannedMinor }, base })
  }
  const submit = (e: FormEvent) => {
    e.preventDefault()
    send(conflict.base)
  }

  return (
    <Panel id="budget-line-form" title={line ? `Edit ${line.id}` : 'New budget line'} onClose={onClose} pending={save.isPending} blocked={conflict.stale !== null}>
      <form id="budget-line-form" noValidate onSubmit={submit} className="space-y-4">
        <FormAlert error={error} />
        {conflict.stale && (
          <StaleSaveNotice
            mine={values}
            current={conflict.stale.current}
            valuesOf={lineValuesOf}
            labels={lineLabels}
            display={lineDisplay}
            onLoadLatest={() => conflict.loadLatest((current) => setValues(lineValuesOf(current)))}
            onOverwrite={() => conflict.overwrite(send)}
            onClose={onClose}
          />
        )}
        <Field label={lineLabels.category}>
          <Choice value={values.category} options={budgetCategories} onChange={set('category')} />
        </Field>
        <Field label={lineLabels.description}>
          <input className={inputClass} value={values.description} onChange={(e) => set('description')(e.target.value)} autoFocus />
        </Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label={lineLabels.currency}>
            <Choice value={values.currency} options={currencies} onChange={set('currency')} />
          </Field>
          <Field label={lineLabels.planned}>
            <input className={inputClass} inputMode="decimal" value={values.planned} placeholder="0.00" onChange={(e) => set('planned')(e.target.value)} />
          </Field>
        </div>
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
  amount: amountText(r.amountMinor),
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
  const blank: RecordValues = { kind: 'EXPENSE', lineId: '', description: '', counterparty: '', reference: '', currency: 'KES', amount: '', occurredOn: '' }
  const [values, setValues] = useState<RecordValues>(() => (record ? recordValuesOf(record) : blank))
  const { error, setError, conflict, save } = useMoneySave<FinancialRecord, RecordInput>(budgetKey(eventId), record, (input, base) => saveRecord(eventId, input, base), onSaved)
  const set = <K extends keyof RecordValues>(key: K) => (value: RecordValues[K]) => setValues((v) => ({ ...v, [key]: value }))
  const open = lines.filter((l) => !l.archivedAt)
  const lineName = (id: string) => {
    const line = lines.find((l) => l.id === id)
    return line ? `${line.description} (${formatMoney(line.plannedMinor, line.currency)})` : 'Not charged to a line'
  }
  const display: FieldDisplay<RecordValues> = { kind: label, lineId: lineName }

  const send = (base?: FinancialRecord) => {
    const amountMinor = toMinor(values.amount)
    if (amountMinor === null) return setError('Enter the amount as a number, with at most two decimals.')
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
  }
  const submit = (e: FormEvent) => {
    e.preventDefault()
    send(conflict.base)
  }

  return (
    <Panel id="financial-record-form" title={record ? `Edit ${record.id}` : 'New financial record'} onClose={onClose} pending={save.isPending} blocked={conflict.stale !== null}>
      <form id="financial-record-form" noValidate onSubmit={submit} className="space-y-4">
        <FormAlert error={error} />
        {conflict.stale && (
          <StaleSaveNotice
            mine={values}
            current={conflict.stale.current}
            valuesOf={recordValuesOf}
            labels={recordLabels}
            display={display}
            onLoadLatest={() => conflict.loadLatest((current) => setValues(recordValuesOf(current)))}
            onOverwrite={() => conflict.overwrite(send)}
            onClose={onClose}
          />
        )}
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label={recordLabels.kind}>
            <Choice value={values.kind} options={recordKinds} onChange={(kind) => setValues((v) => ({ ...v, kind, lineId: kind === 'EXPENSE' ? v.lineId : '' }))} />
          </Field>
          <Field label={recordLabels.occurredOn}>
            <input type="date" className={inputClass} value={values.occurredOn} onChange={(e) => set('occurredOn')(e.target.value)} />
          </Field>
        </div>
        {values.kind === 'EXPENSE' && (
          <Field label={recordLabels.lineId}>
            <select
              className={inputClass}
              value={values.lineId}
              onChange={(e) => {
                const line = open.find((l) => l.id === e.target.value)
                setValues((v) => ({ ...v, lineId: e.target.value, currency: line?.currency ?? v.currency }))
              }}
            >
              <option value="">Not charged to a line</option>
              {values.lineId && !open.some((l) => l.id === values.lineId) && <option value={values.lineId}>{lineName(values.lineId)}</option>}
              {open.map((l) => (
                <option key={l.id} value={l.id}>
                  {lineName(l.id)}
                </option>
              ))}
            </select>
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
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label={recordLabels.currency}>
            <Choice value={values.currency} options={currencies} onChange={set('currency')} />
          </Field>
          <Field label={recordLabels.amount}>
            <input className={inputClass} inputMode="decimal" value={values.amount} placeholder="0.00" onChange={(e) => set('amount')(e.target.value)} />
          </Field>
        </div>
      </form>
    </Panel>
  )
}
