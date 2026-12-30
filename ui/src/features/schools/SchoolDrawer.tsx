import { useState } from 'react'
import { FormDrawer } from '@/components/records/FormDrawer'
import { Field, TextField } from '@/components/records/parts'
import { useDraft } from '@/components/records/useDraft'
import { Select } from '@/components/ui/Select'
import { COUNTIES } from '@/lib/counties'
import { can } from '@/lib/permissions'
import { changesOf } from '@/lib/records/drafts'
import { useSignedInUser } from '@/lib/session'
import { cleanedCode, cleanedDraft, codeProblem, detailsOf, draftOf, draftWords, LIMITS, type SchoolDraft } from './schoolDraft'
import type { SchoolDetails } from './schoolsApi'
import { SCHOOL_CATEGORIES, type SchoolCategory, type ServerSchool } from './serverSchools'
import { useSchoolMutations } from './useSchoolMutations'

interface Props {
  /** The school as the list has it now. Null adds one. */
  school: ServerSchool | null
  /** Why it can no longer be changed here. */
  closed?: string | null
  onClose: () => void
  onSaved: () => void
}

/** Adds a school, or changes the one given. */
export function SchoolDrawer({ school, closed, onClose, onSaved }: Readonly<Props>) {
  const { form, add, update } = useSchoolMutations()
  // Access is given for a school by its name, so the server keeps new names to those who manage access
  const mayName = can(useSignedInUser(), 'access.manageScopes')
  const edit = useDraft(school, draftOf, draftWords)
  const [code, setCode] = useState('')
  const { draft, set } = edit
  const counties: string[] = !draft.county || (COUNTIES as readonly string[]).includes(draft.county) ? [...COUNTIES].sort() : [draft.county, ...[...COUNTIES].sort()]

  const submit = () => {
    const input = cleanedDraft(draft)
    const wrong = school ? null : codeProblem(cleanedCode(code))
    if (wrong) return form.refuse(wrong)
    const details = detailsOf(input)
    if (typeof details === 'string') return form.refuse(details)
    if (!school) return add({ code: cleanedCode(code), ...details }, onSaved)
    // The new values all come from the details, where a category is chosen
    const changes = changesOf<SchoolDraft>(edit.base, details) as Partial<SchoolDetails>
    if (Object.keys(changes).length === 0) return onClose()
    update(school.id, edit.version, changes, onSaved)
  }

  return (
    <FormDrawer
      title={school ? `Change ${school.name}` : 'Add a school'}
      subtitle={school ? school.code : 'Students, visits and access can then name it.'}
      submitLabel={school ? 'Save' : 'Add school'}
      form={form}
      edit={edit}
      closed={closed}
      onSubmit={submit}
      onClose={onClose}
    >
      {!school && (
        <div className="space-y-1.5">
          <TextField label="Code" value={code} maxLength={LIMITS.code} placeholder="KGS-01" onChange={(typed) => setCode(typed.toUpperCase())} />
          <p className="text-xs text-ink-soft">The code cannot be changed later.</p>
        </div>
      )}
      <div className="space-y-1.5">
        <TextField label="Name" value={draft.name} maxLength={LIMITS.name} disabled={Boolean(school) && !mayName} onChange={(name) => set({ name })} />
        {!mayName && (
          <p className="text-xs text-ink-soft">
            {school
              ? 'Only an access administrator can change the name, because access is given by it.'
              : 'Write the name as an access administrator registered it under Access & roles. A name that is not registered is refused.'}
          </p>
        )}
      </div>
      <Field label="Category">
        <Select value={draft.category} onChange={(category) => set({ category: category as SchoolCategory })}>
          <option value="" disabled>
            Choose a category
          </option>
          {SCHOOL_CATEGORIES.map((one) => (
            <option key={one} value={one}>
              {one}
            </option>
          ))}
        </Select>
      </Field>
      <Field label="County">
        <Select value={draft.county} onChange={(county) => set({ county })}>
          <option value="">Not known</option>
          {counties.map((one) => (
            <option key={one} value={one}>
              {one}
            </option>
          ))}
        </Select>
      </Field>
      <TextField label="Type (optional)" value={draft.school_type} maxLength={LIMITS.school_type} placeholder="Girls, boarding" onChange={(school_type) => set({ school_type })} />
    </FormDrawer>
  )
}
