import { useCallback, useEffect, useId, useRef, useState, type SubmitEvent, type ReactNode } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { SidePanel } from '@/components/ui/SidePanel'
import { inputClass, labelClass } from '@/lib/formStyles'
import { StaleSaveNotice } from '@/components/ui/StaleSaveNotice'
import { useStaleSave } from '@/components/ui/useStaleSave'
import { isServerApiMode } from '@/lib/apiMode'
import { beneficiaryStatuses } from '@/lib/beneficiaryStatus'
import { localTodayIso } from '@/lib/dates'
import { errorText } from '@/lib/errors'
import { useKeyedIdempotency } from '@/lib/idempotency'
import { invalidateEach } from '@/lib/invalidateEach'
import { beneficiaryQueryKeys } from '@/features/beneficiaries/beneficiaryQueryKeys'
import { birthReplaced, bornOf, bornProblem, noBirth, type BirthDetails, type TypedBirth } from '@/features/beneficiaries/born'
import { useCaseOwners } from '@/features/beneficiaries/caseOwners'
import { StatusNotSavedError } from '@/features/beneficiaries/serverBeneficiaries'
import { useServerSchoolChoices, type SchoolChoices } from '@/features/schools/serverSchools'
import { useSignedInUser } from '@/lib/session'
import type { FieldLabels } from '@/lib/staleSave'
import {
  beneficiaryCode,
  beneficiaryColleges,
  collegeLevels,
  beneficiaryCounties,
  beneficiaryLevels,
  beneficiarySchools,
  beneficiaryStages,
  createBeneficiary,
  type BeneficiaryInput,
  type BeneficiarySummary,
} from '@/lib/beneficiaryList'
import { saveBeneficiaryDetails } from '@/lib/statusHistory'
import { Button } from '@/components/ui/Button'
import { DateField } from '@/components/ui/DateField'
import { Select } from '@/components/ui/Select'

type FormValues = Omit<BeneficiaryInput, 'lastContact' | 'born'>

const demoSchools: SchoolChoices = { schools: beneficiarySchools, colleges: beneficiaryColleges }
const noSchools: SchoolChoices = { schools: [], colleges: [] }

const blank = (caseOwner = ''): FormValues => ({
  name: '',
  stage: 'Secondary student',
  school: isServerApiMode ? '' : beneficiarySchools[0],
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
  if (!v.school) return 'Choose a school.'
  if (v.stage === 'Secondary student' && !v.caseOwner) return 'Choose a case owner. Add one under Volunteers if the list is empty.'
  return null
}

const placesFor = (stage: FormValues['stage'], choices: SchoolChoices) =>
  stage === 'College student'
    ? { schoolLabel: 'College or university', schools: choices.colleges, levels: collegeLevels }
    : { schoolLabel: labels.school, schools: choices.schools, levels: beneficiaryLevels }

const withStage = (v: FormValues, stage: FormValues['stage'], choices: SchoolChoices): FormValues => {
  const { schools, levels } = placesFor(stage, choices)
  const keep = (value: string, options: readonly string[]) => (options.includes(value) ? value : (options[0] ?? ''))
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
  disabled = false,
  emptyText = 'Not set',
}: {
  label: string
  value: T
  options: readonly T[]
  onChange: (value: T) => void
  disabled?: boolean
  emptyText?: string
}) {
  return (
    <Field label={label}>
      <Select value={value} disabled={disabled} onChange={(v) => onChange(v as T)}>
        {!options.includes(value) && <option value={value}>{value || emptyText}</option>}
        {options.map((option) => (
          <option key={option}>{option}</option>
        ))}
      </Select>
    </Field>
  )
}

const birthHints: Record<BirthDetails, string> = {
  missing: 'Not recorded yet. It tells when this person turns eighteen.',
  recorded: 'Already recorded, and shown only to those who confirm ages. Fill this in only to correct it.',
  verified: 'Already confirmed from a document. Fill this in only to correct it. It then has to be confirmed again. Once the person was invited as an adult, it can no longer be corrected.',
}

function BirthFields({ value, known, onChange }: Readonly<{ value: TypedBirth; known?: BirthDetails; onChange: (change: Partial<TypedBirth>) => void }>) {
  const hintId = useId()
  const hold = useCallback((isHeld: boolean) => onChange({ isHeld }), [onChange])
  return (
    <div className="space-y-1.5">
      <Field label={known === undefined || known === 'missing' ? 'Date of birth (optional)' : 'Correct the date of birth'}>
        <DateField value={value.date} max={localTodayIso()} onChange={(date) => onChange({ date })} onHeld={hold} />
      </Field>
      {!value.date && !value.isHeld && (
        <Field label="Year of birth, if the day is not known">
          <input className={inputClass} inputMode="numeric" maxLength={4} value={value.year} aria-describedby={known && hintId} onChange={(e) => onChange({ year: e.target.value })} />
        </Field>
      )}
      {known && known !== 'missing' && !value.date && value.year.trim() !== '' && (
        <p role="status" className="text-xs text-ink">
          If the full date is recorded, a year alone replaces it, and the day and month are lost.
        </p>
      )}
      {known && (
        <p id={hintId} className="text-xs text-ink-soft">
          {birthHints[known]}
        </p>
      )}
    </div>
  )
}

interface BeneficiaryFormProps {
  beneficiary?: BeneficiarySummary
  onClose: () => void
  onSaved: (saved: BeneficiarySummary) => void
}

export function BeneficiaryForm({ beneficiary, onClose, onSaved }: BeneficiaryFormProps) {
  const queryClient = useQueryClient()
  const formId = useId()
  const conflict = useStaleSave(beneficiary)
  const user = useSignedInUser()
  const owners = useCaseOwners(conflict.base?.caseOwner)
  // Someone who is no case owner on the team can still take the case themself
  const caseOwners = isServerApiMode && user.name && !owners.names.includes(user.name) ? [...owners.names, user.name] : owners.names
  const serverSchools = useServerSchoolChoices()
  const choices = serverSchools.choices ?? (isServerApiMode ? noSchools : demoSchools)
  // Picking a stage picks a school that goes with it, which needs the list
  const awaitingSchools = isServerApiMode && !serverSchools.choices
  const { sendOnce } = useKeyedIdempotency()
  // Moves only when the person takes up someone else's version: finishing a half-saved change is the same submission
  const startedFromRef = useRef(beneficiary?.version)
  const [values, setValues] = useState<FormValues>(() => (beneficiary ? valuesOf(beneficiary) : blank(isServerApiMode ? user.name : caseOwners[0])))
  const [birth, setBirth] = useState(noBirth)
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
  const changeBirth = useCallback((change: Partial<TypedBirth>) => setBirth((now) => ({ ...now, ...change })), [])
  const places = placesFor(values.stage, choices)

  const send = (base?: BeneficiarySummary): boolean => {
    if (savingRef.current) return false
    const problem = problemWith(values) ?? bornProblem(birth)
    setError(problem)
    if (problem) return false
    const born = bornOf(birth)
    const cleaned: Omit<BeneficiaryInput, 'lastContact'> = { ...values, name: values.name.trim().replace(/\s+/g, ' '), ...(born && { born }) }
    savingRef.current = true
    setSaving(true)
    void (async () => {
      try {
        const saved = await sendOnce([base?.id, startedFromRef.current, cleaned], (idempotencyKey) =>
          base
            ? saveBeneficiaryDetails(base, cleaned, { idempotencyKey })
            : createBeneficiary({ ...cleaned, lastContact: 'No contact yet' }, { idempotencyKey }),
        )
        await invalidateEach(queryClient, beneficiaryQueryKeys)
        if (mountedRef.current) onSaved(saved)
      } catch (err) {
        const partly = err instanceof StatusNotSavedError
        if (partly && base) conflict.advance(base, err.saved)
        const stale = conflict.caught(err, base?.id)
        if (partly || stale) void invalidateEach(queryClient, beneficiaryQueryKeys)
        if (!stale && mountedRef.current) setError(errorText(err, 'This record could not be saved. Try again.'))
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
      subtitle={conflict.base && beneficiaryCode(conflict.base)}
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
            alsoReplaces={birthReplaced(birth, conflict.stale.current?.birthDetails)}
            busy={saving}
            onLoadLatest={() => {
              setError(null)
              conflict.loadLatest((current) => {
                startedFromRef.current = current.version
                setValues(valuesOf(current))
                setBirth(noBirth)
              })
            }}
            onOverwrite={() =>
              conflict.overwrite((current) => {
                startedFromRef.current = current.version
                return send(current)
              })
            }
            onClose={safeClose}
          />
        )}
        <Field label={labels.name}>
          <input className={inputClass} value={values.name} onChange={(e) => set('name')(e.target.value)} autoFocus />
        </Field>
        {isServerApiMode && <BirthFields value={birth} known={conflict.base?.birthDetails} onChange={changeBirth} />}
        <Choice
          label={labels.stage}
          value={values.stage}
          options={beneficiaryStages}
          disabled={awaitingSchools}
          onChange={(stage) => setValues((v) => withStage(v, stage, choices))}
        />
        <Choice
          label={places.schoolLabel}
          value={values.school}
          options={places.schools}
          disabled={awaitingSchools}
          emptyText={awaitingSchools && !serverSchools.failed ? 'Loading schools…' : undefined}
          onChange={set('school')}
        />
        {serverSchools.failed && (
          <p role="alert" className="text-sm text-danger">
            The schools could not be loaded.{' '}
            <Button type="button" variant="link" disabled={serverSchools.loading} onClick={serverSchools.retry}>
              Try again
            </Button>
          </p>
        )}
        <Choice label={labels.level} value={values.level} options={places.levels} onChange={set('level')} />
        <Choice label={labels.county} value={values.county} options={beneficiaryCounties} onChange={set('county')} />
        <Choice label={labels.caseOwner} value={values.caseOwner} options={caseOwners} onChange={set('caseOwner')} />
        {owners.failed && (
          <p role="alert" className="text-sm text-danger">
            The other case owners could not be loaded.{' '}
            <Button type="button" variant="link" disabled={owners.isLoading} onClick={owners.retry}>
              Try again
            </Button>
          </p>
        )}
        <Choice label={labels.status} value={values.status} options={beneficiaryStatuses} onChange={set('status')} />
      </form>
    </SidePanel>
  )
}
