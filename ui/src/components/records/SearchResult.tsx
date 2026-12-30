interface Props {
  /** Null until a search is answered. */
  found: number | null
  max: number
  none: string
}

/** How a search ended. It is on the page before there is a result, or a screen reader would not read the result out. */
export function SearchResult({ found, max, none }: Readonly<Props>) {
  const words = found === null ? '' : found === 0 ? none : found >= max ? `The first ${max} are shown. Type more of the name to narrow them down.` : `${found} found.`
  return (
    <p role="status" className="text-xs text-ink-soft">
      {words}
    </p>
  )
}
