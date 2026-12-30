import { useQuery } from '@tanstack/react-query'
import { isServerApiMode } from '@/lib/apiMode'
import { UserFacingError } from '@/lib/errors'
import { getAll } from '@/lib/serverRecords'

export const SCHOOL_CATEGORIES = ['National', 'Extra-County', 'County', 'Sub-County', 'College'] as const
export type SchoolCategory = (typeof SCHOOL_CATEGORIES)[number]

export interface ServerSchool {
  id: string
  version: number
  code: string
  name: string
  category: SchoolCategory
  county: string
  /** Such as "Girls, boarding". */
  school_type: string
  archived_at: string | null
  archive_reason: string
}

export const schoolChoicesKey = ['school-choices'] as const

/** The current schools this person may see, or the archived ones. */
export const loadSchools = ({ archived, signal }: { archived?: boolean; signal?: AbortSignal } = {}): Promise<ServerSchool[]> =>
  getAll<ServerSchool>('/schools', { archived: archived || null }, signal)

const named = (rows: readonly ServerSchool[], name: string) => {
  const wanted = name.trim().toLowerCase()
  return rows.find((s) => s.name.trim().toLowerCase() === wanted) ?? null
}

/** `orArchived` also looks among archived schools: records keep the school they were at. */
export async function findSchool(name: string, { orArchived = false, signal }: { orArchived?: boolean; signal?: AbortSignal } = {}): Promise<ServerSchool | null> {
  const current = named(await loadSchools({ signal }), name)
  if (current || !orArchived) return current
  return named(await loadSchools({ archived: true, signal }), name)
}

export async function schoolIdFor(name: string): Promise<string> {
  const school = await findSchool(name)
  if (!school) throw new UserFacingError(`No school called "${name.trim()}" is registered. Check the name, or ask for the school to be added.`)
  return school.id
}

export interface SchoolChoices {
  schools: readonly string[]
  colleges: readonly string[]
}

const toChoices = (rows: ServerSchool[]): SchoolChoices => ({
  schools: rows.filter((s) => s.category !== 'College').map((s) => s.name),
  colleges: rows.filter((s) => s.category === 'College').map((s) => s.name),
})

/** `choices` is null in the demo, and until the server's list has loaded. */
export function useServerSchoolChoices() {
  const { data, isError, isFetching, refetch } = useQuery({
    queryKey: schoolChoicesKey,
    queryFn: ({ signal }) => loadSchools({ signal }),
    enabled: isServerApiMode,
    select: toChoices,
  })
  return { choices: data ?? null, failed: isError && !data, loading: isFetching, retry: () => void refetch() }
}
