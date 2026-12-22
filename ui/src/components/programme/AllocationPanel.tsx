import { useId, useState, type SubmitEvent } from 'react'
import { StaleSaveNotice } from '@/components/ui/StaleSaveNotice'
import { inputClass } from '@/lib/formStyles'
import type { FieldDisplay, FieldLabels } from '@/lib/staleSave'
import { label } from '@/lib/missions'
import { beneficiaryStore, useBeneficiaries } from '@/lib/beneficiaryList'
import { amountText, currencies, toMinor } from '@/lib/eventBudgets'
import {
  allocationCandidates,
  allocationKey,
  recipientKindLabel,
  recipientKinds,
  saveAllocation,
  supportKinds,
  type AllocationInput,
  type MissionAllocation,
} from '@/lib/missionAllocations'
import { schoolNames } from '@/lib/schoolDirectory'
import { Field, FormAlert, Panel } from './moneyForm'
import { MoneyField } from '@/components/ui/MoneyField'
import { Segmented } from '@/components/ui/Segmented'
import { useMoneySave } from './useMoneySave'
import { formatAmount, formatCount } from '@/lib/masks'
import { RadioGroup } from '@/components/ui/Toggles'
import { Select } from '@/components/ui/Select'

type AllocationValues = Omit<AllocationInput, 'beneficiaryId' | 'schoolName' | 'need' | 'count' | 'amountMinor'> & {
  beneficiaryId: string
  schoolName: string
  need: string
  count: string
  amount: string
}

const allocationValuesOf = (a: MissionAllocation): AllocationValues => ({
  recipientKind: a.recipientKind,
  beneficiaryId: a.beneficiaryId ?? '',
  schoolName: a.schoolName ?? '',
  need: a.need ?? '',
  count: a.count === null ? '' : String(a.count),
  supportKind: a.supportKind,
  description: a.description,
  currency: a.currency,
  amount: formatAmount(amountText(a.amountMinor)),
})

const allocationLabels = {
  recipientKind: 'Allocated to',
  beneficiaryId: 'College student',
  schoolName: 'School',
  need: 'Need',
  count: 'How many it supports',
  supportKind: 'Kind of support',
  description: 'What it pays for',
  currency: 'Currency',
  amount: 'Amount',
} satisfies FieldLabels<AllocationValues>

function ApprovalNote({ allocation }: { allocation?: MissionAllocation }) {
  if (allocation?.approval)
    return (
      <p className="rounded-lg bg-warning/10 px-3 py-2 text-sm text-ink">
        {allocation.id} is approved. Changing what it pays, to whom or how much returns it to draft, and it stops counting in the totals until someone other than you approves it.
      </p>
    )
  return <p className="text-sm text-ink-soft">Allocations are saved as drafts. They count in the totals only once someone who did not draft or change them approves them.</p>
}

export function AllocationPanel({ eventId, allocation, onClose, onSaved }: { eventId: string; allocation?: MissionAllocation; onClose: () => void; onSaved: (saved: MissionAllocation) => void }) {
  useBeneficiaries()
  const formId = useId()
  const blank: AllocationValues = { recipientKind: 'BENEFICIARY', beneficiaryId: '', schoolName: '', need: '', count: '', supportKind: 'SCHOLARSHIP', description: '', currency: 'KES', amount: '' }
  const [values, setValues] = useState<AllocationValues>(() => (allocation ? allocationValuesOf(allocation) : blank))
  const { error, setError, conflict, save } = useMoneySave<MissionAllocation, AllocationInput>(allocationKey(eventId), allocation, (input, base) => saveAllocation(eventId, input, base), onSaved)
  const fieldsLocked =
    save.isPending ||
    (conflict.stale !== null && (conflict.stale.current === null || Boolean(conflict.stale.current.archivedAt)))
  const set = <K extends keyof AllocationValues>(key: K) => (value: AllocationValues[K]) => {
    setValues((v) => ({ ...v, [key]: value }))
    if (error) setError(null)
  }
  const parsedAmount = toMinor(values.amount)
  const amountInvalid = error !== null && (parsedAmount === null || parsedAmount <= 0)
  const students = allocationCandidates()
  const studentName = (id: string) => students.find((s) => s.id === id)?.name ?? beneficiaryStore.get(id)?.name ?? id
  const display: FieldDisplay<AllocationValues> = { recipientKind: (k) => recipientKindLabel[k], beneficiaryId: studentName, supportKind: label }

  const send = (base?: MissionAllocation): boolean => {
    if (save.isInFlight()) return false
    const { amount, count, ...rest } = values
    const amountMinor = toMinor(amount)
    if (amountMinor === null) {
      setError('Enter the amount as a number, with at most two decimals.')
      return false
    }
    setError(null)
    save.mutate({
      input: {
        ...rest,
        need: rest.need.trim() || null,
        description: rest.description.trim(),
        beneficiaryId: rest.beneficiaryId || null,
        schoolName: rest.schoolName || null,
        count: count.trim() ? Number(count) : null,
        amountMinor,
      },
      base,
    })
    return true
  }

  const normalizedMine: AllocationValues = {
    ...values,
    beneficiaryId: values.recipientKind === 'BENEFICIARY' ? values.beneficiaryId : '',
    schoolName: values.recipientKind === 'SCHOOL' ? values.schoolName : '',
    need: values.recipientKind === 'NEED' ? values.need : '',
    count: values.recipientKind === 'BENEFICIARY' ? '' : values.count,
    amount: parsedAmount !== null ? formatAmount(amountText(parsedAmount)) : values.amount,
  }
  const submit = (e: SubmitEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (save.isInFlight() || conflict.stale !== null) return
    send(conflict.base)
  }

  return (
    <Panel id={formId} title={conflict.base ? `Edit ${conflict.base.id}` : 'New allocation'} onClose={onClose} pending={save.isPending} isInFlight={save.isInFlight} blocked={conflict.stale !== null}>
      <form id={formId} noValidate onSubmit={submit} className="space-y-4">
        <FormAlert error={error} />
        {conflict.stale && (
          <StaleSaveNotice
            mine={normalizedMine}
            current={conflict.stale.current}
            valuesOf={allocationValuesOf}
            labels={allocationLabels}
            display={display}
            busy={save.isPending}
            onLoadLatest={() => {
              setError(null)
              conflict.loadLatest((current) => setValues(allocationValuesOf(current)))
            }}
            onOverwrite={() => conflict.overwrite(send)}
            onClose={() => { if (!save.isInFlight()) onClose() }}
          />
        )}
        <ApprovalNote allocation={conflict.base} />
        <fieldset disabled={fieldsLocked} className="space-y-4">
          <RadioGroup
            name="recipientKind"
            legend={allocationLabels.recipientKind}
            options={recipientKinds}
            optionLabel={(k) => recipientKindLabel[k]}
            value={values.recipientKind}
            onChange={set('recipientKind')}
          />
          {values.recipientKind === 'BENEFICIARY' && (
            <Field label={allocationLabels.beneficiaryId}>
              <Select value={values.beneficiaryId} onChange={(v) => set('beneficiaryId')(v)}>
                <option value="">Choose a college student</option>
                {values.beneficiaryId && !students.some((s) => s.id === values.beneficiaryId) && <option value={values.beneficiaryId}>{studentName(values.beneficiaryId)}, no longer a college student</option>}
                {students.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name}, {s.school}
                  </option>
                ))}
              </Select>
              <span className="block text-xs text-ink-soft">Only current college students are listed. Mission-school children are recorded as a school count.</span>
            </Field>
          )}
          {values.recipientKind === 'SCHOOL' && (
            <Field label={allocationLabels.schoolName}>
              <Select value={values.schoolName} onChange={(v) => set('schoolName')(v)}>
                <option value="">Choose a school</option>
                {schoolNames.map((s) => (
                  <option key={s} value={s}>
                    {s}
                  </option>
                ))}
              </Select>
            </Field>
          )}
          {values.recipientKind === 'NEED' && (
            <Field label={allocationLabels.need}>
              <input className={inputClass} value={values.need} maxLength={80} onChange={(e) => set('need')(e.target.value)} />
            </Field>
          )}
          {values.recipientKind !== 'BENEFICIARY' && (
            <Field label={values.recipientKind === 'SCHOOL' ? 'Number of students' : 'Number of people'}>
              <input type="text" autoComplete="off" className={`${inputClass} tabular-nums`} inputMode="numeric" aria-invalid={error !== null && values.count.trim() !== '' && Number(values.count) <= 0 ? true : undefined} value={values.count} onChange={(e) => set('count')(formatCount(e.target.value))} />
            </Field>
          )}
          <Segmented
            label={allocationLabels.supportKind}
            size="field"
            value={values.supportKind}
            options={supportKinds}
            optionLabel={label}
            disabled={fieldsLocked}
            onChange={set('supportKind')}
          />
          <Field label={allocationLabels.description}>
            <input className={inputClass} value={values.description} onChange={(e) => set('description')(e.target.value)} />
          </Field>
          <MoneyField
            label={allocationLabels.amount}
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
