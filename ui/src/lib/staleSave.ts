export type FieldLabels<V> = { [K in keyof V]?: string }
export type FieldDisplay<V> = { [K in keyof V]?: (value: V[K]) => string }

export interface FieldChange {
  key: string
  label: string
  theirs: string
  mine: string
}

const blank = (value: unknown) => value === null || value === undefined || (typeof value === 'string' && value.trim() === '')

const plain = (value: unknown): string => {
  if (blank(value)) return 'Not set'
  if (typeof value === 'boolean') return value ? 'Yes' : 'No'
  if (Array.isArray(value)) return value.length ? value.map(plain).join(', ') : 'None'
  return typeof value === 'string' ? value.trim() : String(value)
}

const rawEqual = (a: unknown, b: unknown): boolean => {
  if (blank(a) && blank(b)) return true
  if (typeof a === 'string' && typeof b === 'string') return a.trim() === b.trim()
  if (Array.isArray(a) && Array.isArray(b)) {
    if (a.length !== b.length) return false
    const sa = [...a].map(String).sort()
    const sb = [...b].map(String).sort()
    return sa.every((v, i) => v === sb[i])
  }
  return Object.is(a, b)
}

export function changedFields<V>(mine: V, theirs: V, labels: FieldLabels<V>, display: FieldDisplay<V> = {}): FieldChange[] {
  return (Object.keys(labels) as (keyof V)[]).flatMap((key) => {
    if (rawEqual(theirs[key], mine[key])) return []
    const show = (value: V[typeof key]) => {
      if (blank(value)) return plain(value)
      const formatted = display[key]?.(value)
      return formatted && formatted.trim() ? formatted.trim() : plain(value)
    }
    const [their, my] = [show(theirs[key]), show(mine[key])]
    if (their === my) {
      return [
        {
          key: String(key),
          label: labels[key] ?? String(key),
          theirs: `${their} (${String(theirs[key])})`,
          mine: `${my} (${String(mine[key])})`,
        },
      ]
    }
    return [{ key: String(key), label: labels[key] ?? String(key), theirs: their, mine: my }]
  })
}
