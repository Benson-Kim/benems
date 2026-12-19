import { useState, type FormEvent } from 'react'
import { StaleSaveNotice } from '@/components/ui/StaleSaveNotice'
import { inputClass } from '@/lib/formStyles'
import type { FieldDisplay, FieldLabels } from '@/lib/staleSave'
import { label } from '@/lib/missions'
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
import { Choice, Field, FormAlert, Panel } from './moneyForm'
import { useMoneySave } from './useMoneySave'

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
  amount: amountText(a.amountMinor),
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
  const blank: AllocationValues = { recipientKind: 'BENEFICIARY', beneficiaryId: '', schoolName: '', need: '', count: '', supportKind: 'SCHOLARSHIP', description: '', currency: 'KES', amount: '' }
  const [values, setValues] = useState<AllocationValues>(() => (allocation ? allocationValuesOf(allocation) : blank))
  const { error, setError, conflict, save } = useMoneySave<MissionAllocation, AllocationInput>(allocationKey(eventId), allocation, (input, base) => saveAllocation(eventId, input, base), onSaved)
  const set = <K extends keyof AllocationValues>(key: K) => (value: AllocationValues[K]) => setValues((v) => ({ ...v, [key]: value }))
  const students = allocationCandidates()
  const studentName = (id: string) => students.find((s) => s.id === id)?.name ?? id
  const display: FieldDisplay<AllocationValues> = { recipientKind: (k) => recipientKindLabel[k], beneficiaryId: studentName, supportKind: label }

  const send = (base?: MissionAllocation) => {
    const { amount, count, ...rest } = values
    const amountMinor = toMinor(amount)
    if (amountMinor === null) return setError('Enter the amount as a number, with at most two decimals.')
    setError(null)
    save.mutate({ input: { ...rest, beneficiaryId: rest.beneficiaryId || null, schoolName: rest.schoolName || null, count: count.trim() ? Number(count) : null, amountMinor }, base })
  }
  const submit = (e: FormEvent) => {
    e.preventDefault()
    send(conflict.base)
  }

  return (
    <Panel id="allocation-form" title={allocation ? `Edit ${allocation.id}` : 'New allocation'} onClose={onClose} pending={save.isPending} blocked={conflict.stale !== null}>
      <form id="allocation-form" noValidate onSubmit={submit} className="space-y-4">
        <FormAlert error={error} />
        {conflict.stale && (
          <StaleSaveNotice
            mine={values}
            current={conflict.stale.current}
            valuesOf={allocationValuesOf}
            labels={allocationLabels}
            display={display}
            onLoadLatest={() => conflict.loadLatest((current) => setValues(allocationValuesOf(current)))}
            onOverwrite={() => conflict.overwrite(send)}
            onClose={onClose}
          />
        )}
        <ApprovalNote allocation={allocation} />
        <Field label={allocationLabels.recipientKind}>
          <select className={inputClass} value={values.recipientKind} onChange={(e) => set('recipientKind')(e.target.value as AllocationValues['recipientKind'])}>
            {recipientKinds.map((k) => (
              <option key={k} value={k}>
                {recipientKindLabel[k]}
              </option>
            ))}
          </select>
        </Field>
        {values.recipientKind === 'BENEFICIARY' && (
          <Field label={allocationLabels.beneficiaryId}>
            <select className={inputClass} value={values.beneficiaryId} onChange={(e) => set('beneficiaryId')(e.target.value)}>
              <option value="">Choose a college student</option>
              {values.beneficiaryId && !students.some((s) => s.id === values.beneficiaryId) && <option value={values.beneficiaryId}>{values.beneficiaryId}, no longer a college student</option>}
              {students.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}, {s.school}
                </option>
              ))}
            </select>
            <span className="block text-xs text-ink-soft">Only current college students are listed. Mission-school children are recorded as a school count.</span>
          </Field>
        )}
        {values.recipientKind === 'SCHOOL' && (
          <Field label={allocationLabels.schoolName}>
            <select className={inputClass} value={values.schoolName} onChange={(e) => set('schoolName')(e.target.value)}>
              <option value="">Choose a school</option>
              {schoolNames.map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
            </select>
          </Field>
        )}
        {values.recipientKind === 'NEED' && (
          <Field label={allocationLabels.need}>
            <input className={inputClass} value={values.need} maxLength={80} onChange={(e) => set('need')(e.target.value)} />
          </Field>
        )}
        {values.recipientKind !== 'BENEFICIARY' && (
          <Field label={values.recipientKind === 'SCHOOL' ? 'Number of students' : 'Number of people'}>
            <input className={inputClass} inputMode="numeric" value={values.count} onChange={(e) => set('count')(e.target.value)} />
          </Field>
        )}
        <Field label={allocationLabels.supportKind}>
          <Choice value={values.supportKind} options={supportKinds} onChange={set('supportKind')} />
        </Field>
        <Field label={allocationLabels.description}>
          <input className={inputClass} value={values.description} onChange={(e) => set('description')(e.target.value)} />
        </Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label={allocationLabels.currency}>
            <Choice value={values.currency} options={currencies} onChange={set('currency')} />
          </Field>
          <Field label={allocationLabels.amount}>
            <input className={inputClass} inputMode="decimal" value={values.amount} placeholder="0.00" onChange={(e) => set('amount')(e.target.value)} />
          </Field>
        </div>
      </form>
    </Panel>
  )
}
