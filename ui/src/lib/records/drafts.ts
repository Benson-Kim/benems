import { formatDate } from '@/lib/dates'

/** A draft is what a form would send. Comparing it with the record it started from gives the change to save. */

const sorted = (value: unknown): unknown => (Array.isArray(value) ? [...value].sort() : value)
const isSame = (a: unknown, b: unknown) => JSON.stringify(sorted(a)) === JSON.stringify(sorted(b))

/** The fields that differ, with their new values. */
export function changesOf<T extends object>(from: T, to: T): Partial<T> {
  const names = Object.keys(from) as (keyof T)[]
  return Object.fromEntries(names.filter((name) => !isSame(from[name], to[name])).map((name) => [name, to[name]])) as Partial<T>
}

/**
 * The latest record with this person's own changes on top. `pairs` lists fields that mean something only together, so
 * nobody's half of one is joined to somebody else's.
 */
export function rebased<T extends object>(base: T, draft: T, latest: T, pairs: readonly (readonly string[])[] = []): T {
  const mine: Record<string, unknown> = { ...changesOf(base, draft) }
  for (const pair of pairs) {
    if (pair.some((name) => name in mine)) for (const name of pair) mine[name] = draft[name as keyof T]
  }
  return { ...latest, ...mine }
}

export interface Overlap {
  /** The fields somebody else changed. */
  readonly theirs: readonly string[]
  /** Those of them this person changed too, with what the field holds now, where that can be put in words. */
  readonly both: readonly { label: string; now: string | null }[]
}

const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/

/** How a form names its fields and puts their values in words. */
export interface DraftWords {
  readonly labels: Readonly<Record<string, string>>
  /** Fields that mean something only together. */
  readonly pairs?: readonly (readonly string[])[]
  /** Null where the general wording will do. */
  readonly inWords?: (name: string, value: unknown) => string | null
}

function inWords(name: string, value: unknown): string | null {
  if (name.endsWith('_id') || name.endsWith('_ids')) return null
  if (typeof value === 'boolean') return value ? 'Yes' : 'No'
  if (Array.isArray(value)) return value.join(', ') || 'None'
  if (typeof value === 'string' && value) return ISO_DATE.test(value) ? formatDate(value) : value
  return 'Empty'
}

/**
 * Where somebody else's changes meet this person's. A field that now holds what this person typed is left out:
 * that is their own save coming back, or two people who agree.
 */
export function overlapOf<T extends object>(base: T, draft: T, latest: T, words: DraftWords): Overlap {
  const labelOf = (name: string) => words.labels[name] ?? name
  const said = (name: string) => words.inWords?.(name, latest[name as keyof T]) ?? inWords(name, latest[name as keyof T])
  const mine = changesOf(base, draft)
  const apart = changesOf(draft, latest)
  const theirs = Object.keys(changesOf(base, latest)).filter((name) => name in apart)
  return {
    theirs: theirs.map(labelOf),
    both: theirs.filter((name) => name in mine).map((name) => ({ label: labelOf(name), now: said(name) })),
  }
}
