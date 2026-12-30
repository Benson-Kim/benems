import { scopedQueryKey, type Viewer } from '@/lib/scopedQueryKey'
import type { Period } from './types'

/** Cache keys of committee records, rooted at the person and the access they were read under. */
export function workspacesKeys(viewer: Viewer) {
  const under = (...parts: unknown[]) => scopedQueryKey(viewer, 'workspaces', ...parts)
  return {
    all: under(),
    own: under('own'),
    list: under('list'),
    one: (id: string) => under('one', id),
    roster: (id: string) => under('roster', id),
    motions: (id: string) => under('motions', id),
    links: under('links'),
    pinned: under('pinned'),
    schools: (search: string) => under('schools', search),
    window: (id: string) => under('window', id),
    calendar: (schoolId: string, period: Period) => under('calendar', schoolId, period),
  }
}
