export function mean(values: readonly number[]): number | null {
  const finite = values.filter(Number.isFinite)
  if (!finite.length) return null
  const total = finite.reduce((sum, value) => sum + value, 0)
  return Math.round((total / finite.length) * 10) / 10
}
