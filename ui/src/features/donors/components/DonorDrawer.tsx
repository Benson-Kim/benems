import { useState } from 'react'
import { FormDrawer } from '@/components/records/FormDrawer'
import { Field, TextField } from '@/components/records/parts'
import { Select } from '@/components/ui/Select'
import { TextArea } from '@/components/ui/TextArea'
import type { Donor, DonorInput } from '../api/types'
import { useDonorMutations } from '../hooks/useDonorMutations'
import { donorProblem, MAX_ADDRESS, MAX_NAME, MAX_TEXT } from '../model/validation'
import { PARTNER_KINDS, partnerKindWords, type PartnerKind } from '../model/words'

const MAX_EMAIL = 254
const MAX_PHONE = 32

const blank: DonorInput = { display_name: '', partner_kind: 'foundation', contact_email: null, phone: '', country_code: '', billing_address: '', notes: '' }
const FIELDS = Object.keys(blank) as (keyof DonorInput)[]

const inputOf = (donor: Donor): DonorInput => ({
  display_name: donor.display_name,
  partner_kind: donor.partner_kind,
  contact_email: donor.contact_email || null,
  phone: donor.phone,
  country_code: donor.country_code,
  billing_address: donor.billing_address,
  notes: donor.notes,
})

/** Adds a donor, or changes the one given. */
export function DonorDrawer({ donor, onClose }: Readonly<{ donor?: Donor; onClose: () => void }>) {
  const { form, create, update } = useDonorMutations()
  // The record as it was opened, so a change saved meanwhile by someone else is refused and not overwritten
  const [opened] = useState(donor)
  const [values, setValues] = useState<DonorInput>(() => (donor ? inputOf(donor) : blank))
  const set = (changes: Partial<DonorInput>) => setValues((now) => ({ ...now, ...changes }))

  const submit = () => {
    const input = { ...values, display_name: values.display_name.trim(), contact_email: values.contact_email?.trim() || null }
    const problem = donorProblem(input)
    if (problem) return form.refuse(problem)
    if (!opened) return create(input, onClose)
    const before = inputOf(opened)
    const changed = FIELDS.filter((field) => input[field] !== before[field])
    if (changed.length === 0) return onClose()
    update(opened, Object.fromEntries(changed.map((field) => [field, input[field]])), onClose)
  }

  return (
    <FormDrawer
      title={opened ? 'Change donor' : 'Add a donor'}
      subtitle="Only staff see these details. The donor sees the name."
      submitLabel={opened ? 'Save' : 'Add donor'}
      form={form}
      onSubmit={submit}
      onClose={onClose}
    >
      <TextField label="Name" value={values.display_name} maxLength={MAX_NAME} onChange={(display_name) => set({ display_name })} />
      <Field label="Kind">
        <Select value={values.partner_kind} onChange={(kind) => set({ partner_kind: kind as PartnerKind })}>
          {PARTNER_KINDS.map((one) => (
            <option key={one} value={one}>
              {partnerKindWords[one]}
            </option>
          ))}
        </Select>
      </Field>
      <TextField label="Email" value={values.contact_email ?? ''} maxLength={MAX_EMAIL} onChange={(contact_email) => set({ contact_email })} />
      <TextField label="Phone" value={values.phone} maxLength={MAX_PHONE} onChange={(phone) => set({ phone })} />
      <TextField label="Country (two letters)" value={values.country_code} maxLength={2} onChange={(code) => set({ country_code: code.toUpperCase() })} />
      <Field label="Billing address">
        <TextArea rows={3} maxLength={MAX_ADDRESS} value={values.billing_address} onChange={(e) => set({ billing_address: e.target.value })} />
      </Field>
      <Field label="Notes for staff">
        <TextArea rows={4} maxLength={MAX_TEXT} value={values.notes} onChange={(e) => set({ notes: e.target.value })} />
      </Field>
    </FormDrawer>
  )
}
