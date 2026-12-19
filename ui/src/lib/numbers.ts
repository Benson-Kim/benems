export function mean(values: readonly number[]): number | null {
  if (!values.length) return null
  const total = values.reduce((sum, value) => sum + value, 0)
  return Math.round((total / values.length) * 10) / 10
}
