import type { QueryClient, QueryKey } from '@tanstack/react-query'

/** Marks every query under each key as out of date and reloads the ones on screen. Never rejects. */
export const invalidateEach = async (client: QueryClient, keys: readonly QueryKey[]): Promise<void> => {
  await Promise.allSettled(keys.map((queryKey) => client.invalidateQueries({ queryKey })))
}
