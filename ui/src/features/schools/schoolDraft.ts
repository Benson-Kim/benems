import type { DraftWords } from '@/lib/records/drafts'
import type { SchoolDetails } from './schoolsApi'
import type { SchoolCategory, ServerSchool } from './serverSchools'

export const LIMITS = { code: 32, name: 128, school_type: 64 } as const

/** A form can be open before a category is chosen. */
export type SchoolDraft = Omit<SchoolDetails, 'category'> & { category: SchoolCategory | '' }

export const draftOf = (school: ServerSchool | null): SchoolDraft => ({
  name: school?.name ?? '',
  category: school?.category ?? '',
  county: school?.county ?? '',
  school_type: school?.school_type ?? '',
})

export const draftWords: DraftWords = { labels: { name: 'Name', category: 'Category', county: 'County', school_type: 'Type' } }

const CODE = /^[A-Z0-9](?:[A-Z0-9/-]{0,30}[A-Z0-9])?$/

const cleaned = (text: string) => text.trim().replace(/\s+/g, ' ')

export const cleanedDraft = (draft: SchoolDraft): SchoolDraft => ({ ...draft, name: cleaned(draft.name), school_type: draft.school_type.trim() })

export const cleanedCode = (code: string) => cleaned(code).toUpperCase()

export const codeProblem = (code: string): string | null =>
  CODE.test(code) ? null : 'Give the school a code of letters and digits, for example KGS-01. Hyphens and slashes may stand between them.'

export const detailsOf = ({ category, ...rest }: SchoolDraft): SchoolDetails | string => {
  if (!rest.name) return 'Enter the name of the school.'
  if (!category) return 'Choose a category.'
  return { ...rest, category }
}
