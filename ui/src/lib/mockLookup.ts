export function lookup<T>(map: ReadonlyMap<string, T>, id: string): T {
  const value = map.get(id)
  if (value === undefined) throw new Error(`Unknown mock id ${id}`)
  return value
}
