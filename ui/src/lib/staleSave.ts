export type FieldLabels<V> = { [K in keyof V]?: string }
export type FieldDisplay<V> = { [K in keyof V]?: (value: V[K]) => string }

export interface FieldChange {
  key: string
  label: string
  theirs: string
  mine: string
}

const blank = (value: unknown) => value === null || value === undefined || value === ''

const plain = (value: unknown): string => {
  if (blank(value)) return 'Not set'
  if (typeof value === 'boolean') return value ? 'Yes' : 'No'
  if (Array.isArray(value)) return value.length ? value.map(plain).join(', ') : 'None'
  return String(value)
}

export function changedFields<V>(mine: V, theirs: V, labels: FieldLabels<V>, display: FieldDisplay<V> = {}): FieldChange[] {
  return (Object.keys(labels) as (keyof V)[]).flatMap((key) => {
    const show = (value: V[typeof key]) => (blank(value) ? plain(value) : (display[key]?.(value) ?? plain(value)))
    const [their, my] = [show(theirs[key]), show(mine[key])]
    return their === my ? [] : [{ key: String(key), label: labels[key] ?? String(key), theirs: their, mine: my }]
  })
}
