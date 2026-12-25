export const MAX_SEARCH = 100

const RECORD_ID = /^[A-Za-z0-9-]{1,64}$/

type Value = string | boolean
/** How one filter is read from a link. Anything unreadable gives the default, so an old or edited link still opens the list. */
export type Reader<T> = (raw: string | null) => T

export const oneOf =
  <T extends string, D extends string>(options: readonly T[], fallback: D): Reader<T | D> =>
  (raw) =>
    options.find((option) => option === raw) ?? fallback
export const text: Reader<string> = (raw) => (raw ?? '').slice(0, MAX_SEARCH)
export const flag: Reader<boolean> = (raw) => raw === '1'
export const recordId: Reader<string> = (raw) => (raw && RECORD_ID.test(raw) ? raw : '')

export interface LinkFilters<T> {
  read: (params: URLSearchParams) => T
  /** The link for a changed set of filters. Defaults are left out, and other parts of the link are kept. */
  write: (params: URLSearchParams, change: Partial<T>) => URLSearchParams
}

export function linkFilters<T extends object>(readers: { [K in keyof T]: Reader<T[K]> }): LinkFilters<T> {
  const names = Object.keys(readers) as (keyof T & string)[]
  const read = (params: URLSearchParams) => Object.fromEntries(names.map((name) => [name, readers[name](params.get(name))])) as T
  return {
    read,
    write: (params, change) => {
      const next = { ...read(params), ...change }
      const result = new URLSearchParams(params)
      for (const name of names) {
        const value = next[name] as Value
        if (value === readers[name](null)) result.delete(name)
        else result.set(name, value === true ? '1' : String(value).slice(0, MAX_SEARCH))
      }
      return result
    },
  }
}
