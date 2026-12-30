/** How a list is ordered, or which half of it is shown, hides nothing. */
const HIDES_NOTHING: ReadonlySet<string> = new Set(['sort', 'archived'])

/** Without filters there may still be records elsewhere, which this person's access does not cover. */
export function emptyList(what: string, filters: object): string {
  const isNarrowed = Object.entries(filters).some(([name, value]) => !HIDES_NOTHING.has(name) && value && value !== 'all')
  const which = 'archived' in filters && filters.archived ? `archived ${what}` : what
  return isNarrowed ? `No ${which} match these filters.` : `There are no ${which} to show you yet.`
}
