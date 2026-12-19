import { useState, type FormEvent, type ReactNode } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { SidePanel } from '@/components/ui/SidePanel'
import { ModalButton } from '@/components/ui/Modal'
import { StaleSaveNotice } from '@/components/ui/StaleSaveNotice'
import { useStaleSave } from '@/components/ui/useStaleSave'
import { beneficiaryStatuses } from '@/lib/beneficiaryStatus'
import type { FieldLabels } from '@/lib/staleSave'
import {
  beneficiaryColleges,
  collegeLevels,
  beneficiaryCounties,
  beneficiaryLevels,
  beneficiarySchools,
  beneficiaryStages,
  createBeneficiary,
  updateBeneficiary,
  type BeneficiaryInput,
  type BeneficiarySummary,
} from '@/lib/beneficiaryList'
import { caseOwnerChoices } from '@/lib/teamMembers'

type FormValues = Omit<BeneficiaryInput, 'lastContact'>

const blank = (caseOwner = ''): FormValues => ({
  name: '',
  stage: 'Secondary student',
  school: beneficiarySchools[0],
  level: beneficiaryLevels[0],
  county: beneficiaryCounties[0],
  caseOwner,
  status: beneficiaryStatuses[0],
})

const valuesOf = ({ name, stage, school, level, county, caseOwner, status }: BeneficiarySummary): FormValues => ({
  name,
  stage,
  school,
  level,
  county,
  caseOwner,
  status,
})

const labels = {
  name: 'Full name',
  stage: 'Stage',
  school: 'School',
  level: 'Level',
  county: 'County',
  caseOwner: 'Case owner',
  status: 'Status',
} satisfies FieldLabels<FormValues>

const problemWith = (v: FormValues) => {
  if (v.name.trim().split(/\s+/).length < 2) return 'Enter the beneficiary’s first and last name.'
  if (v.stage === 'Secondary student' && !v.caseOwner) return 'Choose a case owner. Add one under Volunteers if the list is empty.'
  return null
}

const placesFor = (stage: FormValues['stage']) =>
  stage === 'College student'
    ? { schoolLabel: 'College or university', schools: beneficiaryColleges, levels: collegeLevels }
    : { schoolLabel: labels.school, schools: beneficiarySchools, levels: beneficiaryLevels }

const withStage = (v: FormValues, stage: FormValues['stage']): FormValues => {
  const { schools, levels } = placesFor(stage)
  const keep = (value: string, options: readonly string[]) => (options.includes(value) ? value : options[0])
  return { ...v, stage, school: keep(v.school, schools), level: keep(v.level, levels) }
}

const inputClass =
  'w-full rounded-lg border border-line bg-surface px-3 py-2.5 text-sm text-ink focus:border-action focus:outline-none'

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="block space-y-1.5">
      <span className="text-sm font-medium text-ink">{label}</span>
      {children}
    </label>
  )
}

function Choice<T extends string>({
  label,
  value,
  options,
  onChange,
}: {
  label: string
  value: T
  options: readonly T[]
  onChange: (value: T) => void
}) {
  return (
    <Field label={label}>
      <select className={inputClass} value={value} onChange={(e) => onChange(e.target.value as T)}>
        {!options.includes(value) && <option value={value}>{value || 'Not set'}</option>}
        {options.map((option) => (
          <option key={option}>{option}</option>
        ))}
      </select>
    </Field>
  )
}

interface BeneficiaryFormProps {
  beneficiary?: BeneficiarySummary
  onClose: () => void
  onSaved: (saved: BeneficiarySummary) => void
}

export function BeneficiaryForm({ beneficiary, onClose, onSaved }: BeneficiaryFormProps) {
  const queryClient = useQueryClient()
  const [caseOwners] = useState(() => caseOwnerChoices(beneficiary?.caseOwner))
  const [values, setValues] = useState<FormValues>(() => (beneficiary ? valuesOf(beneficiary) : blank(caseOwners[0])))
  const [error, setError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const conflict = useStaleSave(beneficiary)
  const set = <K extends keyof FormValues>(key: K) => (value: FormValues[K]) => setValues((v) => ({ ...v, [key]: value }))
  const places = placesFor(values.stage)

  const send = async (base?: BeneficiarySummary) => {
    const problem = problemWith(values)
    setError(problem)
    if (problem) return
    setSaving(true)
    try {
      const saved = base
        ? await updateBeneficiary(base.id, base.version, values)
        : await createBeneficiary({ ...values, lastContact: 'No contact yet' })
      void queryClient.invalidateQueries()
      onSaved(saved)
    } catch (err) {
      if (!conflict.caught(err)) setError('This record could not be saved. Try again.')
    } finally {
      setSaving(false)
    }
  }

  const submit = (e: FormEvent) => {
    e.preventDefault()
    void send(conflict.base)
  }

  return (
    <SidePanel
      open
      onClose={onClose}
      title={beneficiary ? `Edit ${beneficiary.name}` : 'Add beneficiary'}
      subtitle={beneficiary?.id}
      footer={
        <>
          <ModalButton type="button" onClick={onClose}>
            Cancel
          </ModalButton>
          <ModalButton type="submit" form="beneficiary-form" variant="primary" disabled={saving || conflict.stale !== null}>
            {beneficiary ? 'Save changes' : 'Add beneficiary'}
          </ModalButton>
        </>
      }
    >
      <form id="beneficiary-form" noValidate onSubmit={submit} className="space-y-4">
        {error && (
          <p role="alert" className="rounded-lg bg-danger/10 px-3 py-2 text-sm text-danger">
            {error}
          </p>
        )}
        {conflict.stale && (
          <StaleSaveNotice
            mine={values}
            current={conflict.stale.current}
            valuesOf={valuesOf}
            labels={labels}
            onLoadLatest={() => conflict.loadLatest((current) => setValues(valuesOf(current)))}
            onOverwrite={() => conflict.overwrite((current) => void send(current))}
            onClose={onClose}
          />
        )}
        <Field label={labels.name}>
          <input className={inputClass} value={values.name} onChange={(e) => set('name')(e.target.value)} autoFocus />
        </Field>
        <Choice
          label={labels.stage}
          value={values.stage}
          options={beneficiaryStages}
          onChange={(stage) => setValues((v) => withStage(v, stage))}
        />
        <Choice label={places.schoolLabel} value={values.school} options={places.schools} onChange={set('school')} />
        <Choice label={labels.level} value={values.level} options={places.levels} onChange={set('level')} />
        <Choice label={labels.county} value={values.county} options={beneficiaryCounties} onChange={set('county')} />
        <Choice label={labels.caseOwner} value={values.caseOwner} options={caseOwners} onChange={set('caseOwner')} />
        <Choice label={labels.status} value={values.status} options={beneficiaryStatuses} onChange={set('status')} />
      </form>
    </SidePanel>
  )
}
