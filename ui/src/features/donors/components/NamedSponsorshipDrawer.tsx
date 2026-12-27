import { useState } from 'react'
import { FormDrawer } from '@/components/records/FormDrawer'
import { Loaded } from '@/components/records/Loaded'
import { Field } from '@/components/records/parts'
import { Select } from '@/components/ui/Select'
import type { Donor } from '../api/types'
import { usePolicies } from '../hooks/queries'
import { useDonorMutations } from '../hooks/useDonorMutations'

/** Chooses the approved policy under which adults may share something with this donor, or ends it. */
export function NamedSponsorshipDrawer({ donor, onClose }: Readonly<{ donor: Donor; onClose: () => void }>) {
  const { form, setNamedSponsorship } = useDonorMutations()
  const { list, rows } = usePolicies()
  const [opened] = useState(donor)
  const [policyId, setPolicyId] = useState(donor.sponsorship_policy_id ?? '')
  return (
    <FormDrawer
      title="Named sponsorship"
      subtitle="Only adults who agree themselves can be shown. Turning this off closes every card to the donor at once."
      submitLabel="Save"
      form={form}
      onSubmit={() => setNamedSponsorship(opened, policyId || null, onClose)}
      onClose={onClose}
    >
      <Loaded query={list} what="The policies">
        {() => (
          <Field label="Policy">
            <Select value={policyId} onChange={setPolicyId}>
              <option value="">Off: the donor reads about nobody</option>
              {rows
                .filter(({ status }) => status === 'in_force')
                .map((one) => (
                  <option key={one.id} value={one.id}>
                    {one.label} ({one.code})
                  </option>
                ))}
            </Select>
          </Field>
        )}
      </Loaded>
    </FormDrawer>
  )
}
