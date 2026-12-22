import { useEffect, useId, useRef, useState, type SubmitEvent, type ReactNode } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { SidePanel } from '@/components/ui/SidePanel'
import { inputClass, labelClass } from '@/lib/formStyles'
import { StaleSaveNotice } from '@/components/ui/StaleSaveNotice'
import { useStaleSave } from '@/components/ui/useStaleSave'
import { beneficiaryStatuses } from '@/lib/beneficiaryStatus'
import { UserFacingError } from '@/lib/errors'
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
import { caseOwnerChoices, useTeamMembers } from '@/lib/teamMembers'
import { Button } from '@/components/ui/Button'
import { Select } from '@/components/ui/Select'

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

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="block space-y-1.5">
      <span className={labelClass}>{label}</span>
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
      <Select value={value} onChange={(v) => onChange(v as T)}>
        {!options.includes(value) && <option value={value}>{value || 'Not set'}</option>}
        {options.map((option) => (
          <option key={option}>{option}</option>
        ))}
      </Select>
    </Field>
  )
}

interface BeneficiaryFormProps {
  beneficiary?: BeneficiarySummary
  onClose: () => void
  onSaved: (saved: BeneficiarySummary) => void
}

export function BeneficiaryForm({ beneficiary, onClose, onSaved }: BeneficiaryFormProps) {
  useTeamMembers()
  const queryClient = useQueryClient()
  const formId = useId()
  const conflict = useStaleSave(beneficiary)
  const caseOwners = caseOwnerChoices(conflict.base?.caseOwner)
  const [values, setValues] = useState<FormValues>(() => (beneficiary ? valuesOf(beneficiary) : blank(caseOwners[0])))
  const [error, setError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const savingRef = useRef(false)
  const mountedRef = useRef(true)
  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
    }
  }, [])
  const set = <K extends keyof FormValues>(key: K) => (value: FormValues[K]) => setValues((v) => ({ ...v, [key]: value }))
  const places = placesFor(values.stage)

  const send = (base?: BeneficiarySummary): boolean => {
    if (savingRef.current) return false
    const problem = problemWith(values)
    setError(problem)
    if (problem) return false
    const cleaned: FormValues = { ...values, name: values.name.trim().replace(/\s+/g, ' ') }
    savingRef.current = true
    setSaving(true)
    void (async () => {
      try {
        const saved = base
          ? await updateBeneficiary(base.id, base.version, cleaned)
          : await createBeneficiary({ ...cleaned, lastContact: 'No contact yet' })
        await queryClient.invalidateQueries()
        if (mountedRef.current) onSaved(saved)
      } catch (err) {
        if (conflict.caught(err, base?.id)) {
          void queryClient.invalidateQueries()
        } else if (mountedRef.current) {
          setError(err instanceof UserFacingError && err.message.trim() ? err.message : 'This record could not be saved. Try again.')
        }
      } finally {
        savingRef.current = false
        if (mountedRef.current) setSaving(false)
      }
    })()
    return true
  }

  const safeClose = () => {
    if (!savingRef.current) onClose()
  }

  const submit = (e: SubmitEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (savingRef.current || conflict.stale !== null) return
    send(conflict.base)
  }

  return (
    <SidePanel
      open
      onClose={safeClose}
      title={conflict.base ? `Edit ${conflict.base.name}` : 'Add beneficiary'}
      subtitle={conflict.base?.id}
      footer={
        <>
          <Button type="button" onClick={safeClose} disabled={saving}>
            Cancel
          </Button>
          <Button type="submit" form={formId} variant="primary" disabled={saving || conflict.stale !== null}>
            {conflict.base ? 'Save changes' : 'Add beneficiary'}
          </Button>
        </>
      }
    >
      <form id={formId} noValidate onSubmit={submit} className="space-y-4">
        {error && (
          <p role="alert" className="rounded-lg bg-danger/10 px-3 py-2 text-sm text-danger">
            {error}
          </p>
        )}
        {conflict.stale && (
          <StaleSaveNotice
            mine={{ ...values, name: values.name.trim().replace(/\s+/g, ' ') }}
            current={conflict.stale.current}
            valuesOf={valuesOf}
            labels={labels}
            busy={saving}
            onLoadLatest={() => {
              setError(null)
              conflict.loadLatest((current) => setValues(valuesOf(current)))
            }}
            onOverwrite={() => conflict.overwrite(send)}
            onClose={safeClose}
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
