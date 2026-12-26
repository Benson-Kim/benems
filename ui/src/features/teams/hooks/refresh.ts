import type { QueryClient, QueryKey } from '@tanstack/react-query'
import type { TeamsKeys } from '../api/keys'

/** Lists on other pages that show team members, duties or tasks. */
const ELSEWHERE = ['missions-api', 'team', 'tasks', 'volunteers', 'volunteer-summary', 'events', 'event', 'missions', 'mission', 'dashboard', 'dashboard-summary', 'messages']

/** Every list and figure that a change to one record can alter, here and on other pages. */
export function refreshAround(client: QueryClient, keys: TeamsKeys) {
  void client.invalidateQueries({ queryKey: keys.lists })
  for (const name of ELSEWHERE) void client.invalidateQueries({ queryKey: [name] })
}

/** Puts a saved record on screen. Reads still on their way are stopped first, so none brings the older one back. */
export async function keepSaved<T>(client: QueryClient, keys: TeamsKeys, queryKey: QueryKey, saved: T) {
  await client.cancelQueries({ queryKey: keys.all })
  client.setQueryData(queryKey, saved)
  refreshAround(client, keys)
}

/** The record on screen is out of date. */
export function reload(client: QueryClient, keys: TeamsKeys, queryKey: QueryKey) {
  void client.invalidateQueries({ queryKey })
  refreshAround(client, keys)
}
