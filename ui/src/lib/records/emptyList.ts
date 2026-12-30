/** How a list is ordered, or which half of it is shown, hides nothing. */
const HIDES_NOTHING: ReadonlySet<string> = new Set(['sort', 'archived'])

/** What an empty list says: nothing matches the filters that are set, or there is nothing at all. */
export function emptyList(what: string, filters: object): string {
  const isNarrowed = Object.entries(filters).some(([name, value]) => !HIDES_NOTHING.has(name) && value && value !== 'all')
  const which = 'archived' in filters && filters.archived ? `archived ${what}` : what
  return isNarrowed ? `No ${which} match these filters.` : `There are no ${which} yet.`
}
