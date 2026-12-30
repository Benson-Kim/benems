import type { QueryClient } from '@tanstack/react-query'
import { scholarshipKeys } from '../api/keys'

/** Lists, figures and notices elsewhere that a change to one application can alter. */
export function refreshAround(client: QueryClient) {
  for (const queryKey of [scholarshipKeys.summary, scholarshipKeys.applications, scholarshipKeys.shortlists, scholarshipKeys.portal, ['messages'], ['dashboard-summary']]) {
    void client.invalidateQueries({ queryKey })
  }
}
