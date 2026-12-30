import { describe, expect, it } from 'vitest'

const sources = import.meta.glob<string>('/src/components/**/*.tsx', { query: '?raw', import: 'default', eager: true })

/** Windows that save with a button and no form, so nothing else keeps a refused date from being saved. */
const WINDOWS = [
  ['a role', 'access/GrantsPanel', 1],
  ['a transfer and a contact log', 'beneficiary/BeneficiaryActionModals', 2],
  ['a status', 'beneficiary/ChangeStatusPanel', 1],
  ['an upload', 'documents/UploadDocumentModal', 1],
  ['a copied observation', 'education/DuplicateObservationPanel', 1],
  ['a family document', 'family/AddFamilyDocumentModal', 1],
  ['a visit and a retreat', 'programme/MissionSchedule', 2],
] as const

describe('a date that cannot be used', () => {
  it.each(WINDOWS)('holds the button that saves %s', (_, file, count) => {
    const source = sources[`/src/components/${file}.tsx`]
    const fields = source.match(/<(?:DateField|LabelledDate)\b(?:=>|[^>])*>/g)?.filter((field) => !field.includes('{...field}')) ?? []
    expect(fields).toHaveLength(count)
    for (const field of fields) expect(field).toContain('onHeld={setIsDateHeld}')
    expect(source.match(/disabled=\{[^}]*\bisDateHeld\b[^}]*\}/g)).toHaveLength(count)
  })
})
